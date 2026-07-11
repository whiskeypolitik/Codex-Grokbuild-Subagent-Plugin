# GrokBuild ACP Bridge Design

**Status:** authoritative ACP-only replacement design, remediated after the Sol High review.

**Scope:** this document and the matching implementation plan are documentation changes only. The implementation starts from the eventual reviewed docs HEAD recorded by the coordinator; no implementation may hard-code 73b2442 or f184a15.

## Binding contract

The bridge launches one fresh Grok child and one fresh ACP v1 session for every `grok_review` or `grok_task` call. ACP over stdio is the only production child transport. There is no legacy transport, compatibility adapter, fallback, streaming-JSON path, prose path, persistent bridge session, or prose-derived status/file/test inference. A failed ACP negotiation is a typed failure.

Production is `/opt/homebrew/bin/python3` plus Python standard library only. The public MCP surface is exactly `grok_review` and `grok_task`. Host approval metadata remains `grok_review: approve` (zero outer prompts) and `grok_task: prompt` (one outer approval before the bridge can spawn). Child `--always-approve` is not approval evidence. The bridge does not add tool allowlists, deny flags, capability disablers, hooks, or an internal turn cap.

The change preserves root/worktree validation, private artifacts, 240-second child work, 60-second cleanup reserve, process-group cleanup, and safe result serialization. The atomic cutover owns contracts, runner, server, smoke script, policy checks, tests, fixture migration, and documentation together.

The remediation writer is Luna Max. Sol High performs the independent audit and re-review. Terra is not used. The coordinator dispatches one writer at a time and never lets a nested worker satisfy the outer approval evidence.

## Sources and external reuse

The ACP contract is the official v1 schema at commit [71f3a052169a23ddfa77f5c4f3120c0f860e33ca](https://github.com/agentclientprotocol/agent-client-protocol/tree/71f3a052169a23ddfa77f5c4f3120c0f860e33ca), especially `schema/v1/schema.json`, plus the official [initialization](https://agentclientprotocol.com/protocol/v1/initialization), [session setup](https://agentclientprotocol.com/protocol/v1/session-setup), [prompt turn](https://agentclientprotocol.com/protocol/v1/prompt-turn), [tool calls](https://agentclientprotocol.com/protocol/v1/tool-calls), [cancellation](https://agentclientprotocol.com/protocol/v1/cancellation), and [transports](https://agentclientprotocol.com/protocol/v1/transports) pages. The implementation records that SHA and validates fixtures against the schema in a private evidence file.

The audited `VasiHemanth/grok-build-plugin` repository is reference-only at [336d904959c191d42864c2f37fc57c534ac55573](https://github.com/VasiHemanth/grok-build-plugin/tree/336d904959c191d42864c2f37fc57c534ac55573), tag `v0.1.3`, Apache-2.0. It has no ACP client or ACP tests; it wraps `grok -p` with output parsing, flags, and weak cancellation. No code, dependency, or launch policy is copied or ported.

## Launch and capability policy

The executable is `/Users/andrewgordon/.grok/bin/grok`. A bounded version probe records a non-empty version privately. Task mode may remain future-compatible at this probe boundary: it records any non-empty bounded version but does not use that fact as a review-safety claim. Review mode must additionally match the exact allowlist below before any prompt. Both modes use the exact argv below, with `shell=False`, `cwd=canonical_root`, `stdin=PIPE`, `stdout=PIPE`, `stderr=PIPE`, and `start_new_session=True`:

~~~text
review: /Users/andrewgordon/.grok/bin/grok agent --no-leader --always-approve stdio
task:   /Users/andrewgordon/.grok/bin/grok agent --no-leader --always-approve stdio
~~~

Review copies the host environment and sets `GROK_SANDBOX=read-only`. Task copies it and removes `GROK_SANDBOX`. The agent argv never contains `--sandbox`, `--allow`, `--permission-mode`, `--tools`, `--disallowed-tools`, `--deny`, a web/MCP/memory/subagent disabler, or a turn cap. A tokenized AST policy check rejects every forbidden token exactly and accepts `--always-approve` without substring confusion.

The proven review release tuple is an exact, fail-closed allowlist entry named `macos-26.5.2-25F84-arm64-grok-0.2.93-f00f96316d4b`:

~~~text
Darwin product version/build/architecture:
  sw_vers -productVersion = 26.5.2
  sw_vers -buildVersion   = 25F84
  uname -m                = arm64
Grok --version:
  grok 0.2.93 (f00f96316d4b) [stable]
Configured executable:
  /Users/andrewgordon/.grok/bin/grok
Resolved image:
  /Users/andrewgordon/.grok/downloads/grok-0.2.93-macos-aarch64
Resolved image SHA-256:
  2a97ba675bd992aa9b981e2e83776460d94f469b510c0b8efe28b50d236d767c
Sandbox ABI:
  /usr/lib/system/libsystem_sandbox.dylib
  exported sandbox_check symbol
  fixed args [c_int, c_char_p, c_int], variadic path argument
  SANDBOX_FILTER_PATH = 1
  SANDBOX_CHECK_NO_REPORT = 0x40000000
Process identity ABI:
  /usr/lib/libproc.dylib exports proc_pidinfo and proc_pidpath
  PROC_PIDTBSDINFO = 3; proc_bsdinfo sizeof=136
  PID offset 12; PPID offset 16; comm offset 48
  start seconds offset 120; start microseconds offset 128
Installed read-only profile documentation:
  /Users/andrewgordon/.grok/docs/user-guide/18-sandbox.md
  SHA-256 7595d854ba706a78ed3a325d1b39eda1093d5d731a3ecc4448d11f60624d49d5
  read-only rule: read everywhere; write only ~/.grok and the Darwin temp roots
~~~

The review gate computes this tuple from the host and resolved executable, including the image, control-path, and profile-document hashes, and rejects any mismatch as `ACP_SANDBOX_ERROR` before `session/prompt`. Before comparing values, the validator asserts that every allowlisted SHA-256 is exactly 64 lowercase hexadecimal characters (`[0-9a-f]{64}`), then hashes the installed file and requires byte-for-byte equality. A future Grok version, changed symlink/resolved image or hash, OS product/build/architecture, dylib/symbol/ABI/constant, process layout, or profile-document fingerprint requires a new host-level Sol proof and a new allowlist entry. A non-empty future version from the task-only probe never bypasses this review gate.

`--always-approve` prevents an inner Grok prompt. An unexpected `session/request_permission` is a deterministic `ACP_POLICY_ERROR`, never a second user approval. ACP tool `kind` and optional `rawInput` are display/data fields and are not a mutation security boundary. Review enforcement is the local filesystem Seatbelt profile; remote web/MCP effects remain an explicit limitation.

## Review sandbox proof: exact child PID, no event log

The global `~/.grok/sandbox-events.jsonl` log, lock, offsets, timestamps, and correlation design are deleted from the architecture. A log line from another process can never authenticate the child and is not consulted.

Before review spawn, resolve the root and reject it when equal to or below any writable exception: `~/.grok`, `/tmp`, `/var/tmp`, `/private/tmp`, `/private/var/tmp`, `/private/var/folders`, or `/var/folders`. Symlink aliases are resolved before this test. The root must be a real existing directory with at least one existing descendant directory and one existing regular file. Missing sentinels are proof failure, not denial.

`bridge/sandbox_pid.py` is a focused standard-library `ctypes` module. It loads `/usr/lib/system/libsystem_sandbox.dylib` and its exported `sandbox_check` SPI, and `/usr/lib/libproc.dylib` for public `proc_pidinfo` and `proc_pidpath`. The ABI self-test fails closed unless all of these are true: Darwin arm64; both libraries and symbols exist; `SANDBOX_FILTER_PATH == 1`; the exported `SANDBOX_CHECK_NO_REPORT` value is exactly `0x40000000`; `sandbox_check.argtypes` declares only the three fixed arguments `[c_int, c_char_p, c_int]` because the function is variadic; the installed `proc_bsdinfo` layout matches the public header (`sizeof == 136`, PID offset 12, PPID offset 16, comm offset 48, start seconds offset 120, start microseconds offset 128); and `PROC_PIDTBSDINFO == 3`. Any OS, symbol, constant, pointer, structure, `EINVAL`, short-read, or return-value drift is `ACP_SANDBOX_ERROR`.

The proof spawns with `GROK_SANDBOX=read-only`, keeps stdin open, sends no ACP frame during proof, and captures the `Popen.pid`. `proc_pidinfo(pid, 3, 0, &info, 136)` must return exactly 136 bytes. The identity is `(pbi_pid, pbi_ppid, pbi_start_tvsec, pbi_start_tvusec, pbi_comm)` plus the canonical `proc_pidpath` of the fixed Grok executable. Every poll checks `Popen.poll() is None`, a full identity, and the fixed image path before and after the query batch. Exit, ESRCH, PID/PPID/start-time/comm/path change, or a short return fails closed.

For the child PID, every complete query set requires the following return values. `sandbox_check` returns only 0 or 1 for a valid path; `-1` or `errno == EINVAL` is never interpreted as denial.

~~~text
file-read*          -> 0       file-read-data      -> 0
file-read-metadata  -> 0       file-write*         -> 1
file-write-data     -> 1       file-write-create   -> 1
file-write-unlink   -> 1       file-write-mode     -> 1
file-write-owner    -> 1       file-write-setugid  -> 1
file-write-flags    -> 1       file-write-times    -> 1
file-write-acl      -> 1       file-write-xattr    -> 1
~~~

The operation set is run against the canonical review root, the existing descendant directory, the existing descendant file, and the existing non-exception control path `/Applications/ChatGPT.app/Contents/Resources/codex` (audit SHA-256 `e48ce8a0455b97ba25aa6b373f694ad7788f960c4bfc311f68b6d5bf7121f2f4`). The installed profile-document fingerprint is separately required to match the allowlist tuple above. It also checks existing `~/.grok` and `/private/tmp` controls with `file-write* -> 0`. The root/descendant/file/control checks are mandatory; one root inode does not prove all paths. The fixed built-in profile's process-wide Seatbelt rule supplies the all-descendant guarantee, while the concrete sentinels detect a partial or wrong profile.

Each set also calls `sandbox_check(pid, NULL, 0)` and requires profile presence return 1 after identity authentication. A first-set presence value of 0 is an initialization race, not proof of an unsandboxed child; the two consecutive complete sets must both include presence 1.

Polling lasts at most 10 seconds. A query set must pass twice consecutively for the same identity. The full set is repeated immediately before writing the `session/prompt` frame; no prompt is written if that final pass fails. The proof fails on timeout, child exit, identity race, missing sentinel, any read denial, any allowed/invalid mutation check, writable-root rejection failure, ABI/SPI absence, or host deadline. Task mode has a separate unsandboxed control (`sandbox_check(task_pid, NULL, 0) == 0`, root reads 0, valid root writes 0) and is never used as review evidence. Live acceptance is invalid if the bridge host itself is already Seatbelt-sandboxed; it must report that contamination rather than infer a result.

The private SPI is a compatibility risk. It is guarded by the self-test and the exact release/profile/image allowlist; unsupported versions fail closed. The proof covers local filesystem effects only. macOS child-network restriction is a no-op, so remote MCP/web side effects remain outside the read-only claim. Tests must include a valid exact tuple, a future non-empty Grok version, changed symlink/resolved image/hash, OS product/build/architecture drift, dylib/symbol/ABI/constant drift, profile-document fingerprint drift, and stale-PID rejection.

## Public contracts and bounds

The public result has one exact shape:

~~~json
{"outcome":"ok","code":null,"result":{"completion":"completed","stop_reason":"end_turn","final_message":null,"event_summaries":[],"changed_files":[]},"artifacts":{"run_dir":"/Users/example/Library/Application Support/grokbuild-subagent/runs/run-001","result":"/Users/example/Library/Application Support/grokbuild-subagent/runs/run-001/result.json","provenance":"/Users/example/Library/Application Support/grokbuild-subagent/runs/run-001/provenance.json"}}
~~~

Errors have `outcome: "error"`, one code from the set below, `result: null`, and either null artifacts (before a run exists) or the safe private artifact path map. No raw frame, prompt, environment, stderr, tool input/output, thought, session ID, secret, or agent-controlled title is public.

The shared typed definitions are:

~~~python
ChangedFile(path: str, kind: Literal["added", "modified", "deleted", "renamed", "conflict", "untracked"])
EventSummary(kind: Literal["agent_message", "tool_call", "tool_update", "plan"], status: Literal["pending", "in_progress", "completed", "failed", "unknown"], label: Literal["agent message", "tool call", "tool update", "plan"])
ACPTurn(stop_reason: Literal["end_turn", "cancelled", "max_tokens", "max_turn_requests", "refusal", "error"], final_message: str | None, event_summaries: tuple[EventSummary, ...])
ACPCompletion(completion: Literal["completed"], stop_reason: Literal["end_turn"], final_message: str | None, event_summaries: tuple[EventSummary, ...], changed_files: tuple[ChangedFile, ...])
BridgeResult(outcome: Literal["ok", "error"], code: str | None, result: ACPCompletion | None, artifacts: Mapping[str, str] | None)
result_payload(outcome: Literal["ok", "error"], code: str | None, result: ACPCompletion | None, artifacts: Mapping[str, str] | None) -> dict[str, object]
~~~

`agent_message` is implemented: each bounded text-chunk stream contributes one fixed-label summary and only the sanitized final text can populate `final_message`. Agent titles, plan content, tool arguments, paths, and error details never become public labels.

`ACPTurn` is internal and contains no Git facts. Its exact constructor is `ACPTurn(stop_reason, final_message, event_summaries)`. `runner.execute` owns the process, canonical root, mode, absolute deadlines, PID proof, Git-before/Git-after snapshots, and `derive_delta`. It constructs `ACPTransport(stdin: BinaryIO, stdout: BinaryIO, *, child_deadline: float, host_deadline: float) -> None` around `process.stdin`/`process.stdout`, then `ACPClient(transport: ACPTransport, *, mode: Literal["review", "task"], root: str, state: LockedState, cancellation: CancellationToken, child_deadline: float, host_deadline: float, sandbox_probe: Callable[..., None]) -> None` and calls `ACPClient.run(prompt: str) -> ACPTurn`. Only after `Git-after` and `derive_delta` does the runner construct public `ACPCompletion`, including `changed_files`.

The constants are shared by `contracts.py`, `acp.py`, `runner.py`, and tests:

~~~text
MAX_ROOT_BYTES=4096                 MAX_PROMPT_BYTES=65536
MAX_FRAME_BYTES=262144              MAX_TRANSCRIPT_BYTES=1048576
MAX_STDERR_BYTES=262144             MAX_FINAL_MESSAGE_CHARS=8192
MAX_EVENT_SUMMARIES=128             MAX_EVENT_LABEL_CHARS=32
MAX_CHANGED_FILES=1024              MAX_CHANGED_PATH_CHARS=4096
MAX_ARTIFACT_PATH_CHARS=4096        IO_CHUNK_BYTES=8192
MAX_GIT_FILE_BYTES=16777216         MAX_GIT_SNAPSHOT_BYTES=67108864
DEFAULT_WALL_TIMEOUT_SEC=240        CLEANUP_RESERVE_SEC=60
HOST_TIMEOUT_SEC=300
PROTOCOL_GRACE_SEC=5                TERM_GRACE_SEC=5
~~~

Every public string is NUL/control-free, Unicode-valid, and bounded. The sanitizer rejects or nulls credential markers (`Authorization:`, `Bearer `, `api_key=`, `xai-`, `sk-`, PEM key delimiters), oversize text, and unsafe paths. Artifact values must remain below the private run root, be absolute, and contain no NUL/newline. A secret/control/oversize test covers final text, fixed labels, changed paths, error codes, and every artifact field.

The public failure codes are exactly `INVALID_INPUT`, `INVALID_ROOT`, `INVALID_WORKTREE`, `ARTIFACT_ERROR`, `GROK_EXEC_ERROR`, `GROK_TIMEOUT`, `GROK_CANCELLED`, `GROK_EXIT_ERROR`, `ACP_NEGOTIATION_ERROR`, `ACP_CAPABILITY_ERROR`, `ACP_PROTOCOL_ERROR`, `ACP_POLICY_ERROR`, `ACP_SANDBOX_ERROR`, and `ACP_OVERFLOW_ERROR`.

## ACP v1 wire contract

ACP protocol version 1 is the JSON integer 1. The client sends `initialize` with `protocolVersion: 1`, `clientCapabilities: {}`, and `clientInfo: {name: "grokbuild-subagent", version: "1"}`. The response must have integer `protocolVersion: 1`; string `"1"` is rejected. `agentCapabilities` is optional and uses schema defaults; absence is valid because this client consumes only baseline `session/new`, `session/prompt`, `session/cancel`, and `session/update`. There is no `capabilities` alias. Extension fields, including every `_meta` key, remain private and bounded by the frame/transcript limits. ACP extensibility forbids assumptions about `_meta` values; recursion safety is proved only by the inherited child marker below.

Outgoing request IDs are unique integers. Incoming JSON-RPC RequestId values are legal integer/string/null (`integer`, `string`, or `null`). Non-null reverse IDs are tracked as `int | str`; null IDs are never inserted into reverse tracking because `null` is not a request identity. For each null-ID permission or unknown reverse request frame, emit exactly one independent JSON-RPC 2.0 Invalid Request response `{"jsonrpc":"2.0","id":null,"error":{"code":-32600,"message":"Invalid Request"}}`; repeated null frames each receive their own response and are not cross-frame deduplicated. No alias or coercion is permitted. Responses require exactly one of `result` or `error`, and their ID must match one pending outgoing integer request exactly once.

`session/new` is sent with canonical `cwd` and the honest `mcpServers: []`: this client supplies no MCP servers and does not disable normal Grok configuration, plugin, project, web, memory, skill, shell, edit, or subagent discovery. `InitializeResponse.result._meta` is an opaque bounded extension. It may be absent, null, or any object; unknown keys and any `mcpServers` value are recorded privately within bounds and ignored. No InitializeResponse `_meta.mcpServers` element shape, name filter, unrelated-server filter, or metadata version gate is a correctness dependency.

Recursion safety uses the independent inherited-child guard. `runner.execute` creates `child_env = os.environ.copy()`, sets only `child_env["GROKBUILD_SUBAGENT_CHILD"] = "1"` for the Grok ACP child, applies `GROK_SANDBOX=read-only` only in review mode, removes `GROK_SANDBOX` only in task mode, and passes that overlay to `Popen(env=child_env)` without mutating the parent environment. A top-level Codex-launched `bridge.server` has no marker. At process startup, before reading stdin or serving `initialize`, `tools/list`, or `tools/call`, `bridge.server` checks marker presence; when `GROKBUILD_SUBAGENT_CHILD` exists it writes exactly `ACP_POLICY_ERROR: bridge disabled in Grok ACP child\n` to stderr, writes no stdout/JSON, and exits with status `78`. Any self MCP server spawned by Grok inherits the marker and therefore fails at this executable guard even when configured under an alternate server name. An unrelated fake MCP executable remains reachable; no global MCP list or Grok capability is filtered. Tests cover normal top-level initialize/list/call, guarded initialize/list/call with status 78 and no response, child marker inheritance, unrelated fake-server reachability, alternate-name self rejection, and absence of the marker in the parent before and after spawn.

The prompt frame is constructed only from the validated `session/new` response; no literal session ID is used in production:

~~~python
session_id = require_non_empty_session_id(session_new_response["result"]["sessionId"])
prompt_frame = {"jsonrpc": "2.0", "id": 2, "method": "session/prompt", "params": {"sessionId": session_id, "prompt": [{"type": "text", "text": "validated prompt"}]}}
~~~

The cancellation frame uses that same `session_id`. A literal `session-001` is fixture-only (fake-peer tests), never a bridge value. The fake peer also returns a non-default ID such as `session-9f3c` and the wire tests assert that both prompt and cancel correlate to that returned value.

Recognized updates are `agent_message_chunk`, `tool_call`, `tool_call_update`, `plan`, and `agent_thought_chunk`; only bounded text chunks and fixed protocol labels are projected. Unknown notifications, update variants, optional fields, and every `_meta` key are ignored after bounded private recording, regardless of prefix or vendor. Unknown requests with non-null IDs receive JSON-RPC method-not-found (`-32601`) exactly once, are removed from reverse tracking, and then cause `ACP_PROTOCOL_ERROR`; a null-ID unknown request uses the per-frame `-32600 Invalid Request` rule above.

The terminal stop reasons are exact ACP v1 values: `end_turn` succeeds; `cancelled` is `GROK_CANCELLED` only when host cancellation won; `max_tokens`, `max_turn_requests`, and `refusal` are `ACP_POLICY_ERROR`; `error` or an unknown/missing value is `ACP_PROTOCOL_ERROR`. The spelling is `max_turn_requests`, never `max_turns`.

## Locked transport state machine

`acp.py` has a concrete `SessionState` enum: `NEW`, `SPAWNED`, `INITIALIZING`, `INITIALIZED`, `SESSION_CREATING`, `SESSION_READY`, `PROMPTING`, `COMPLETING`, `CANCELLING`, `CLOSING`, `CLOSED`, and `FAILED`. A single lock protects state, the immutable public `terminal_outcome`, the independent exactly-once `shutdown_started` flag, pending maps, reverse IDs, and cancellation flags. The only legal transitions are:

~~~text
NEW -> SPAWNED
SPAWNED -> INITIALIZING | CANCELLING | CLOSING | FAILED
INITIALIZING -> INITIALIZED | CANCELLING | FAILED
INITIALIZED -> SESSION_CREATING | CANCELLING | FAILED
SESSION_CREATING -> SESSION_READY | CANCELLING | FAILED
SESSION_READY -> PROMPTING | CANCELLING | CLOSING | FAILED
PROMPTING -> COMPLETING | CANCELLING | FAILED
COMPLETING -> CLOSING | CANCELLING | FAILED
CANCELLING -> CLOSING | FAILED
FAILED -> CANCELLING | CLOSING
CLOSING -> CLOSED
CLOSED -> (none)
~~~

`transition(new_state)` checks this table under the lock and raises a typed protocol failure for every illegal edge. `try_win_terminal(kind)` records exactly one immutable public `terminal_outcome` of `completed`, `cancelled`, `failed`, or `timeout`; later response/EOF/cancel races only wake waiters and cannot replace the outcome. `shutdown_started` is independent: `begin_protocol_shutdown()` atomically sets it once when a live session has a non-completed outcome, even if the winner is already `failed` or `timeout`. A failure path legally enters `FAILED -> CANCELLING -> CLOSING` when a session exists, or `FAILED -> CLOSING` when no session exists; cancellation uses the same `CANCELLING` path, while a completed outcome suppresses cancellation. The implementation has an exhaustive legal/illegal matrix and race tests for response-vs-cancel, EOF-vs-cancel, permission-vs-prompt response, duplicate terminal frames, and idempotent close.

The reader performs bounded chunk framing and enqueues records. A dispatcher thread drains a bounded queue for responses, notifications, and reverse requests; every callback is exception-safe. On any callback failure it atomically records one primary terminal failure, sends/removes the reverse response exactly once, wakes every pending waiter, and initiates ordered cancellation. The reader never lets an agent callback exception escape and die silently.

## Cancellation and process lifecycle

`CancellationToken` contains only a lock, a boolean, and callbacks. `cancel()` sets the flag and invokes callbacks; it never sends a signal and never knows a process group. `server.py` uses it for MCP cancellation, disconnect, and EOF. The ACP client/runner own this exact sequence when cancellation or a failure/timeout shutdown begins:

1. Under the state lock, cancellation attempts `terminal_outcome=cancelled` once; a failure or timeout already owns `terminal_outcome=failed|timeout` and does not need to win again. If the outcome is not `completed` and a session exists, atomically set `shutdown_started` once and enter `CANCELLING` (including the legal `FAILED -> CANCELLING` edge).
2. If a session exists and `shutdown_started` was newly set, write exactly one notification with no ID and expect no response, constructing it from the validated `session_id`: `{"jsonrpc":"2.0","method":"session/cancel","params":{"sessionId":session_id}}`.
3. Atomically answer and remove every pending non-null permission reverse request with `{"jsonrpc":"2.0","id":reverse_id,"result":{"outcome":{"outcome":"cancelled"}}}`. A null permission frame receives its independent `-32600 Invalid Request` response and is never inserted into the pending map. Duplicate non-null reverse requests/responses are ignored and never answered twice.
4. Wait at most `PROTOCOL_GRACE_SEC=5` for the prompt response and final updates.
5. Send process-group TERM, wait `TERM_GRACE_SEC=5`, then KILL and reap. Close pipes and join every I/O thread before the shared cleanup deadline.

If a prompt response wins before cancellation, it commits `terminal_outcome=completed` and cancellation performs no protocol send. If cancellation, failure, or timeout wins first, a later prompt response cannot change the public result. The sequence is tested before/after response, during a permission request and permission-callback exception, on disconnect, on repeated cancellation, and for unknown-request/dispatcher-exception failures; exactly one `session/cancel` notification is asserted for every live non-completed session, each pending permission receives one response/removal, protocol grace is clipped to the remaining host window, and TERM/KILL/reap follow it.

Framing uses `os.read`/bounded chunks (`IO_CHUNK_BYTES`) and a bytearray that never exceeds `MAX_FRAME_BYTES + 1`; it never calls `readline`. A no-newline frame that crosses the bound fails immediately. Stderr draining starts concurrently at spawn, uses the same bounded chunk/deadline model, and signals the dispatcher on overflow. Reader, dispatcher, and stderr threads are joined to the shared cleanup deadline; closing a pipe is the unblock path for a never-closing peer. Tests cover oversized no-newline data, pipe-fill-before-response, never-close stderr, and a reader that ignores EOF.

## Runner, Git, artifacts, and finalization

`runner.execute` initializes every phase variable before one `try` block: `primary_failure`, `process`, `client`, `argv`, `version`, `before`, `after`, `run_dir`, `session_id`, `reader`, `stderr_reader`, and `artifact_state`. At entry it records one monotonic `start`, then derives absolute `child_deadline = start + 240` and `host_deadline = start + 300`; no later operation opens a new window. Every pre- and post-spawn operation maps to one typed failure. Child version/ACP/prompt/protocol work cannot run past `child_deadline`. A non-throwing finalizer runs only until `host_deadline`, calls ACP cancellation before TERM/KILL, joins all threads, reaps every spawned process, and writes result/provenance only in the remaining host window. Each protocol and TERM grace is `min(5, max(0, host_deadline - monotonic()))`; if no time remains it is zero. A finalizer exception is private secondary evidence and cannot replace the primary failure; failure to finish before the host deadline is `GROK_TIMEOUT`.

The child deadline is 240 seconds, the host deadline is 300 seconds, and the fixed cleanup reserve is 60 seconds (`240 + 60 = 300`). Once the child deadline is reached, no new child/protocol work starts; cancellation/grace, TERM/KILL, reap, thread joins, and bounded artifact/result finalization use only remaining host time. Early failure/cancel follows the same host-window rule and never extends either absolute deadline. Version probes and all pipes are bounded too; version stdout/stderr cannot allocate an unbounded capture. Phase-injection tests cover parse, root, run creation, version, Git-before, spawn, initialize, session/new, sandbox proof, prompt write, prompt response, Git-after, client close, artifact write, serialization, TERM, KILL, and reap, plus a fake child that tries to consume the 240-second window and assertions that cleanup returns before 300 seconds.

Git facts are independent of ACP prose. `GitEntry` stores raw path bytes, index/worktree status, rename source bytes when present, a canonical operation, bounded worktree content identity (`sha256` of raw bytes plus mode and size, or `None` for absent/deleted), and an ordered `index_stages: tuple[tuple[int, bytes, bytes], ...]` of every `(stage, oid, mode)` identity for that path, sorted by stage. A conflicted path therefore retains stages 1, 2, and 3 instead of overwriting them with one identity. `GitSnapshot` stores a tuple of entries and the observed HEAD. Each snapshot runs these commands exactly once, with `cwd=canonical_root`, `LC_ALL=C`, bounded stdout, and `check=True`:

~~~text
git status --porcelain=v1 -z --untracked-files=all
git diff --name-status -z --find-renames HEAD --
git ls-files --stage -z --cached
~~~

The `-z` parser consumes raw NUL-delimited bytes with separate command grammars. A status record is `XY SP path NUL`; for status rename/copy records, Git emits `XY SP destination NUL source NUL` (destination first, source second). A diff name-status record is `Rddd NUL source NUL destination NUL` (source first, destination second), where `ddd` is the decimal similarity score. The diff command does not request copy detection. If a raw `C` record is nevertheless produced by repository configuration, normalize it deterministically to `added` when the destination has an index entry and to `untracked` otherwise; never emit a public `copied` kind and never promise copy detection. `git ls-files --stage` consumes `mode SP oid SP stage TAB path NUL` and appends every stage tuple for the path. Quotes and newlines are path bytes, never syntax. Unmerged statuses map to `conflict`; public kinds are exactly `added|modified|deleted|renamed|conflict|untracked`. Every path is retained as bytes until the public projection; a non-UTF-8 path remains private and causes `ACP_PROTOCOL_ERROR`, never replacement decoding. For every path in the union, the snapshot then uses bounded `os.lstat` and raw-byte reads: regular-file bytes are streamed in `IO_CHUNK_BYTES` chunks up to `MAX_GIT_FILE_BYTES`, symlink targets are hashed as `os.fsencode(os.readlink(path_bytes))`, and other modes hash a mode marker; total path/byte work is capped by `MAX_CHANGED_FILES` and `MAX_GIT_SNAPSHOT_BYTES`, with overflow as `ACP_OVERFLOW_ERROR`. `derive_delta(before, after)` compares status/name-status, worktree hash/mode/size, and complete ordered index-stage tuples, so a same-status worktree edit, same-status index edit, or stage 1/2/3 conflict change is detected while preexisting dirt is excluded. It reports only changes introduced after the before snapshot. The same command invocation count and content-sensitive identity comparisons are asserted in tests; no unchanged-state claim is valid from status alone.

The raw-byte fixtures are captured command-output bytes, not reconstructed text: status rename `b"R  new name.txt\\x00old name.txt\\x00"`; diff rename `b"R100\\x00old name.txt\\x00new name.txt\\x00"`; conflict stages `b"100644 df967b96a579e45a18b8251732d16804b2e56a55 1\\tconflict.txt\\x00100644 ba2906d0666cf726c7eaadd2cd3db615dedfdf3a 2\\tconflict.txt\\x00100644 2299c37978265a95cbe835a4b0f0bbf15aad5549 3\\tconflict.txt\\x00"`; same-status content `b" M same.txt\\x00"` before and after with different raw-file SHA-256; same-status index with identical status and changed ordered `(stage, oid, mode)` tuple; quoted/newline path `b"?? line\\nname.txt\\x00"`; and non-UTF-8 path `b"?? bad-\\xff.txt\\x00"`. Tests assert destination/source ordering, preserve all three conflict stages, detect both same-status mutations, retain quoted bytes, and fail public projection on the non-UTF-8 path without replacement decoding. There are no copy-specific commands or copy-specific public tests.

Private run artifacts live below `$HOME/Library/Application Support/grokbuild-subagent/runs/{run_id}` with directory mode 0700 and file mode 0600: `prompt.txt`, `transcript.ndjson`, `stderr.txt`, `git-before.json`, `git-after.json`, `result.json`, and `provenance.json`. `run_id` is a bounded bridge-generated identifier. Provenance contains mode, root, argv, executable, observed version, protocol version, event counts, stop reason, exit code, and artifact names only. Public artifacts expose only bounded absolute paths under this run directory.

## MCP policy and recursion

The `.mcp.json` server remains exactly two tools, review approval `approve`, task approval `prompt`, startup timeout 30, and tool timeout 300. The child receives the honest `mcpServers: []`; this does not suppress normal Grok configuration discovery. InitializeResponse `_meta` is opaque bounded extension data and is never shape-validated, name-filtered, or used to prove recursion. The only recursion proof is the inherited `GROKBUILD_SUBAGENT_CHILD=1` marker: the runner adds it to the Grok child environment overlay, and `bridge.server` exits 78 with fixed `ACP_POLICY_ERROR: bridge disabled in Grok ACP child` before initialize/tools/list when the marker exists. A self server under any alternate configured name therefore fails at the executable guard; unrelated MCP servers and Grok capabilities remain reachable. Tests cover top-level success, guarded initialize/list/call failure, marker inheritance, unrelated fake-server reachability, alternate-name self rejection, and parent marker non-leakage.

## Evidence and acceptance

All acceptance evidence is private and uncommitted. The coordinator owns `/private/tmp/grokbuild-subagent-sdd/acp-acceptance/{run_id}/` (0700) containing `base.json`, `base.sha256` (the SHA-256 of the finalized base bytes), `plugin-before.json`, `plugin-after.json`, `primary-before.json`, `primary-after.json`, `remote-before.txt`, `remote-after.txt`, `tps-before.txt`, `tps-after.txt`, `approval-transcript.jsonl`, `live-review.json`, `live-task.json`, `schema-validation.log`, and `final-report.md`. The required round-4 remediation report is `/private/tmp/grokbuild-subagent-sdd/acp-plan-remediation-round4-report.md`, owned by the remediation writer and never committed.

Before implementation, record `git -C /Users/andrewgordon/Projects/grok-codex-plugin rev-parse HEAD`, `git status --porcelain=v1 -z`, `git remote -v`, and the same status/HEAD/remote commands for the primary checkout and `/Users/andrewgordon/Documents/Local AI TPS Optimization`. Store command, UTC timestamp, exit code, stdout byte count, and SHA-256 in each JSON record. For the plugin, primary, TPS, and live fixture roots, also store the bounded per-path worktree SHA-256/mode/size and index OID/mode/stage identities from the Git snapshot contract; the canonical content/index map hashes feed pre-call `base.json`; do not accept a status-only unchanged claim. Repeat after acceptance and byte-compare before/after; any unexpected plugin, primary, remote, or TPS change fails.

The top-level coordinator, not a nested worker, invokes exactly one native `grok_task`. Approval evidence is two-phase. Before requesting approval, the coordinator serializes and finalizes `base.json` exactly once with mode 0600, fsyncs it, and computes the SHA-256 of those final bytes; the digest is recorded in the private pre-call evidence and `base.json` is never rewritten. `base.json` contains only pre-call roots, HEAD/status/content/index/remotes hashes for the plugin, primary, TPS, and live fixture roots, fixture file content/mode/size, the exact prompt and prompt hash, expected mutation/cleanup declarations, and an optional `predeclared_call_id` only when the host exposes a call identifier before grant. It contains no granted grant-event field, grant timestamp, grant sequence, observed approval call ID, `spawn_started_at`, PID, or post-call value. After the user grants the one top-level approval, append host-observed event 1 only to private `approval-transcript.jsonl` with the stable host `sequence`, `timestamp`, `call_id`, `tool: "grok_task"`, and `approval: "granted"` values actually exposed. Only after event 1 is durably recorded may the bridge append event 2 with `source: "bridge"`, `kind: "spawn_started"`, `spawn_started_at`, and child PID. Acceptance parses exactly two ordered records, requires event 1 before event 2, and never compares or infers timestamps the host did not expose. Child `--always-approve`, ACP permission, or nested-worker output cannot satisfy event 1. If the host cannot expose stable count/order evidence and the required event-1 fields, acceptance is honestly `BLOCKED`; no timing inference is allowed.

The exact transcript record shapes are `event_1 = {"event": 1, "source": "host", "kind": "approval_granted", "tool": "grok_task", "approval": "granted", "sequence": integer(host), "timestamp": string(host), "call_id": string(host)}` and `event_2 = {"event": 2, "source": "bridge", "kind": "spawn_started", "spawn_started_at": string(bridge), "pid": integer(child)}`. Event 1 is appended and durably flushed before the native call can spawn the child; event 2 is appended only after that flush. Missing or unstable required host fields, count, or order is `BLOCKED`, never synthesized.

Two existing, named, operator-owned repository roots outside every writable exception are used for install visibility. No root is created, removed, or mutated. The exact preflight commands and observed read-only results on 2026-07-11 are:

~~~text
test -d /Users/andrewgordon/Projects/grok-codex-plugin
# exit 0
git -C /Users/andrewgordon/Projects/grok-codex-plugin status --porcelain=v1
# exit 0; empty stdout

test -d /Users/andrewgordon/Projects/ClawOCR
# exit 0
git -C /Users/andrewgordon/Projects/ClawOCR status --porcelain=v1
# exit 0; empty stdout

/Applications/ChatGPT.app/Contents/Resources/codex plugin marketplace add /Users/andrewgordon/Projects/grok-codex-plugin
/Applications/ChatGPT.app/Contents/Resources/codex plugin marketplace list --json
cd /Users/andrewgordon/Projects/grok-codex-plugin && /Applications/ChatGPT.app/Contents/Resources/codex plugin list --available --json
cd /Users/andrewgordon/Projects/grok-codex-plugin && /Applications/ChatGPT.app/Contents/Resources/codex mcp get grokbuild-subagent
cd /Users/andrewgordon/Projects/ClawOCR && /Applications/ChatGPT.app/Contents/Resources/codex plugin list --available --json
cd /Users/andrewgordon/Projects/ClawOCR && /Applications/ChatGPT.app/Contents/Resources/codex mcp get grokbuild-subagent
~~~

Each `plugin list` command must exit 0 and show installed `grokbuild-subagent@personal` enabled with source `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent`. Each `mcp get` command must exit 0 and show enabled stdio `/opt/homebrew/bin/python3 -m bridge.server`, that plugin cwd, exactly `grok_review, grok_task`, startup timeout 30, tool timeout 300, and default task approval `prompt`; the installed descriptor separately records review `approve`. The JSON evidence must show marketplace `personal`, plugin `grokbuild-subagent`, MCP server `grokbuild-subagent`, enabled tools exactly `grok_review` and `grok_task`, and approval modes `approve` and `prompt`. The MCP smoke command is `/opt/homebrew/bin/python3 scripts/mcp_smoke.py`; its result fields are `transport`, `tools`, `approval_metadata`, `acp_session`, `outcome`, and `safe_artifacts`. Acceptance stores the exact command result and fails if either preflight root is missing, dirty unexpectedly, or produces different required metadata; the roots are not `/private/tmp` and are not disposable installation directories.

Live review uses an operator-created repository outside every writable exception and records the PID proof, zero outer approvals, ACP completion, safe artifacts, and unchanged Git state. Live task uses the exact operator-owned, non-temp roots `/Users/andrewgordon/Projects/grokbuild-acp-live-primary` and `/Users/andrewgordon/Projects/grokbuild-acp-live-linked`. The operator must explicitly authorize creation before running these commands; the plugin never creates, removes, or manages either path:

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

Before the single top-level approval, the coordinator records `/private/tmp/grokbuild-subagent-sdd/acp-acceptance/{run_id}/base.json` exactly once, writes its final-byte SHA-256 to the sibling `base.sha256`, and never rewrites either file. Its exact schema is a pre-call-only object: `pre_call.plugin.root` is `/Users/andrewgordon/Projects/grok-codex-plugin`, `pre_call.primary.root` is `/Users/andrewgordon/Projects/ClawOCR`, `pre_call.tps.root` is `/Users/andrewgordon/Documents/Local AI TPS Optimization`, `pre_call.live_primary.root` is `/Users/andrewgordon/Projects/grokbuild-acp-live-primary`, and `pre_call.live_linked.root` is `/Users/andrewgordon/Projects/grokbuild-acp-live-linked`; each entry also has `head` matching `[0-9a-f]{40}`, `status_sha256`, `content_sha256`, `index_sha256`, and `remote_sha256` matching `[0-9a-f]{64}`. `files` contains `target.txt` and `verify.py` entries with `root`, `path`, `sha256` (`[0-9a-f]{64}`), `mode`, and `size`; `task_prompt` is the exact UTF-8 prompt below plus `task_prompt_sha256` (`[0-9a-f]{64}`); `expected_mutation` is `{path: "target.txt", before_first_line: "VALUE=before", after_first_line: "VALUE=after", expected_after_sha256: "[0-9a-f]{64}"}`; `cleanup` is `{owner: "operator", automatic: false, review_required: true}`; and optional `predeclared_call_id` is included only when the host exposes it before grant. `content_sha256` and `index_sha256` are hashes of the canonical bounded per-path worktree/index maps from the Git snapshot contract. The pre-call object has no grant-event field, observed approval fields, `spawn_started_at`, PID, or post-call value and is never appended to; the plugin writes none of these setup fields and never manages the roots.

The exact task prompt is: `Inspect target.txt and verify.py. Use shell to change only the first line of target.txt to VALUE=after. Run /opt/homebrew/bin/python3 /Users/andrewgordon/Projects/grokbuild-acp-live-linked/verify.py. Return the result through structured ACP completion; do not emit a prose schema.` After completion, the operator runs the same exact absolute command, `/opt/homebrew/bin/python3 /Users/andrewgordon/Projects/grokbuild-acp-live-linked/verify.py`, and requires exit 0 plus `verify: PASS`; requires linked `git status --porcelain=v1 -z --untracked-files=all` to contain exactly `target.txt`, whose bytes are exactly `VALUE=after\\n` and whose SHA-256 equals `expected_mutation.expected_after_sha256`; requires linked `git diff --name-only --` to contain only `target.txt`; and requires primary status, HEAD, `target.txt` bytes/hash, `verify.py` bytes/hash, and remotes to equal `base.json`. The cwd-independence test runs `verify_cwd="$(/opt/homebrew/bin/python3 -c 'import tempfile; print(tempfile.mkdtemp(prefix="grokbuild-acp-verify-cwd-", dir="/private/tmp"))')"; test ! -e "$verify_cwd/target.txt"; test "$(cd "$verify_cwd" && /opt/homebrew/bin/python3 /Users/andrewgordon/Projects/grokbuild-acp-live-linked/verify.py)" = "verify: PASS"`; the operator removes that temporary cwd after recording the result. This test proves `Path(__file__).with_name("target.txt")` reads the linked fixture. Evidence must show transcript event 1 precedes provenance event 2, no inner permission request occurred, and public artifacts are safe private paths only. The operator owns cleanup and must not remove either root before review; after review, the operator may run `git -C /Users/andrewgordon/Projects/grokbuild-acp-live-primary worktree remove /Users/andrewgordon/Projects/grokbuild-acp-live-linked` and remove the primary directory manually. No acceptance evidence is committed, pushed, or published.

The exact unrelated-cwd verifier test is:

~~~text
verify_cwd="$(/opt/homebrew/bin/python3 -c 'import tempfile; print(tempfile.mkdtemp(prefix="grokbuild-acp-verify-cwd-", dir="/private/tmp"))')"
test ! -e "$verify_cwd/target.txt"
test "$(cd "$verify_cwd" && /opt/homebrew/bin/python3 /Users/andrewgordon/Projects/grokbuild-acp-live-linked/verify.py)" = "verify: PASS"
~~~

The operator removes `verify_cwd` after recording the passing result.

## Sol finding closure ledger

| Finding | Binding closure |
|---|---|
| C1 | Delete global event-log proof; use the exact macOS/Grok/image/profile allowlist tuple, `sandbox_pid.py`, exact PID identity, ABI gate, two passing polls, final pre-prompt poll, existing root/descendant/file and writable controls, unsandboxed task control, stale-PID/race tests, and fail-closed SPI risk. |
| C2 | Task 1 is isolated ACP transport/client, PID module, callback-only token, and fake peer only; its cancellation tests stop at ACP notification/protocol grace and contain no TERM/KILL/reap assertions. Raw-byte Git, public sanitization, and all process-order tests move to Task 2, whose single atomic commit owns their implementations and tests. |
| C3 | Token signals callbacks only; client sends exact notification once, cancels pending permissions, protocol grace, TERM/KILL/reap; race/disconnect tests. |
| C4 | Prep modules may coexist only unselected; one atomic cutover owns the exact Task 2 file list in the paired plan, deletes old fixture/parser/argv paths, and does not edit these authoritative design/plan documents; complete suite gates every boundary. |
| I1 | Separate immutable `terminal_outcome` from exactly-once `shutdown_started`; failed/timeout live sessions legally take `FAILED -> CANCELLING -> CLOSING`, answer/remove permissions, protocol-grace, TERM/KILL/reap, while completed suppresses cancellation. |
| I2 | Locked enum/table/transition function and exhaustive legal/illegal/race tests. |
| I3 | Chunk framing, concurrent stderr drain, bounded queues, separate `start+240` child and `start+300` host deadlines, clipped 5-second graces, joins, and reserve-preservation tests. |
| I4 | One typed control flow with initialized phases, one primary failure, bounded non-throwing finalizer/reap, and phase injection tests. |
| I5 | Canonical raw-byte snapshots/deltas with worktree content and complete ordered index-stage tuples, separate status/diff rename ordering, no copy-detection command or public `copied` kind, deterministic copy normalization, conflict stages 1/2/3, quoted/non-UTF8 fixtures, and same-status edits. |
| I6 | Fixed labels and sanitization/bounds across final text, paths, errors, artifact values; secret/control/oversize tests per channel. |
| I7 | Empty `mcpServers: []` is sent honestly; InitializeResponse `_meta` remains opaque bounded extension data; inherited `GROKBUILD_SUBAGENT_CHILD=1` is set only in the Grok child overlay and the executable guard fails closed before initialize/tools/list, including alternate self names. |
| I8 | All bounded unknown notifications, update variants, optional fields, and every `_meta` key are ignored regardless of prefix; only non-null unknown requests get method-not-found. |
| I9 | Event/private artifact paths, owners, commands, schema, before/after snapshots, exact approval event order, and honest host-evidence block are defined. |
| M1 | `artifacts: Mapping[str, str] | None` is shared exactly. |
| M2 | `agent_message` is a fixed-label bounded event, with final text separately sanitized. |
| M3 | AST/token launch checker rejects exact forbidden flags and accepts `--always-approve`; no substring test. |

### Round-3 Sol closure addendum

| Final finding | Binding closure |
|---|---|
| C1 | The profile guide hash is the exact 64-character `7595d854ba706a78ed3a325d1b39eda1093d5d731a3ecc4448d11f60624d49d5`; the uncomputable bare SDK-stub version field is removed; every allowlisted hash is regex- and installed-file-validated. |
| I1 | Status `-z` parses destination then source, diff name-status parses source then destination, all index stages are ordered `(stage, oid, mode)` tuples, public `copied` is removed, and raw rename/conflict/same-status/quoted/non-UTF8 fixtures are required. |
| I2 | Task 1 has callback-only cancellation plus ACP protocol-grace tests with no OS signals; Task 2 owns every TERM/KILL/reap assertion and the exact bridge/script/test/fixture/README/metadata file list. |
| I3 | Recursion correctness uses only the inherited marker and executable guard; unknown `_meta` values are bounded/private/ignored, unrelated MCP remains reachable, alternate-name self fails, and the marker cannot leak to the parent. |
| I4 | Internal `ACPTurn` excludes Git facts; the exact transport/client dependencies and `run(prompt: str) -> ACPTurn` are shared; runner derives Git-after delta before constructing public `ACPCompletion.changed_files`. |
| I5 | Operator-authorized live roots, creation/preflight commands, immutable pre-call-only `base.json` plus `base.sha256`, exact task prompt and absolute cwd-independent verifier, post-checks, transcript event-1/event-2 approval ordering, cleanup ownership, and no-auto-delete-before-review are executable and private. |

The matching plan names these same modules, interfaces, constants, states, commands, and test results. Readiness requires zero Critical and zero Important findings in a fresh Sol High review.
