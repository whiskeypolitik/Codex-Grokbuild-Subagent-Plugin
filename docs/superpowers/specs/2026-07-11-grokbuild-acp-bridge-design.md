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

The executable is `/Users/andrewgordon/.grok/bin/grok`. A bounded version probe records a non-empty version privately. Both modes use the exact argv below, with `shell=False`, `cwd=canonical_root`, `stdin=PIPE`, `stdout=PIPE`, `stderr=PIPE`, and `start_new_session=True`:

~~~text
review: /Users/andrewgordon/.grok/bin/grok agent --no-leader --always-approve stdio
task:   /Users/andrewgordon/.grok/bin/grok agent --no-leader --always-approve stdio
~~~

Review copies the host environment and sets `GROK_SANDBOX=read-only`. Task copies it and removes `GROK_SANDBOX`. The agent argv never contains `--sandbox`, `--allow`, `--permission-mode`, `--tools`, `--disallowed-tools`, `--deny`, a web/MCP/memory/subagent disabler, or a turn cap. A tokenized AST policy check rejects every forbidden token exactly and accepts `--always-approve` without substring confusion.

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

The operation set is run against the canonical review root, the existing descendant directory, the existing descendant file, and one existing non-exception profile-fingerprint path. It also checks existing `~/.grok` and `/private/tmp` controls with `file-write* -> 0`. The root/descendant/file checks are mandatory; one root inode does not prove all paths. The fixed built-in profile's process-wide Seatbelt rule supplies the all-descendant guarantee, while the concrete sentinels detect a partial or wrong profile.

Each set also calls `sandbox_check(pid, NULL, 0)` and requires profile presence return 1 after identity authentication. A first-set presence value of 0 is an initialization race, not proof of an unsandboxed child; the two consecutive complete sets must both include presence 1.

Polling lasts at most 10 seconds. A query set must pass twice consecutively for the same identity. The full set is repeated immediately before writing the `session/prompt` frame; no prompt is written if that final pass fails. The proof fails on timeout, child exit, identity race, missing sentinel, any read denial, any allowed/invalid mutation check, writable-root rejection failure, ABI/SPI absence, or host deadline. Task mode has a separate unsandboxed control (`sandbox_check(task_pid, NULL, 0) == 0`, root reads 0, valid root writes 0) and is never used as review evidence. Live acceptance is invalid if the bridge host itself is already Seatbelt-sandboxed; it must report that contamination rather than infer a result.

The private SPI is a compatibility risk. It is guarded by the self-test and the live Grok/macOS version gate; unsupported versions fail closed. The proof covers local filesystem effects only. macOS child-network restriction is a no-op, so remote MCP/web side effects remain outside the read-only claim.

## Public contracts and bounds

The public result has one exact shape:

~~~json
{"outcome":"ok","code":null,"result":{"completion":"completed","stop_reason":"end_turn","final_message":null,"event_summaries":[],"changed_files":[]},"artifacts":{"run_dir":"/Users/example/Library/Application Support/grokbuild-subagent/runs/run-001","result":"/Users/example/Library/Application Support/grokbuild-subagent/runs/run-001/result.json","provenance":"/Users/example/Library/Application Support/grokbuild-subagent/runs/run-001/provenance.json"}}
~~~

Errors have `outcome: "error"`, one code from the set below, `result: null`, and either null artifacts (before a run exists) or the safe private artifact path map. No raw frame, prompt, environment, stderr, tool input/output, thought, session ID, secret, or agent-controlled title is public.

The shared typed definitions are:

~~~python
ChangedFile(path: str, kind: Literal["added", "modified", "deleted", "renamed", "untracked"])
EventSummary(kind: Literal["agent_message", "tool_call", "tool_update", "plan"], status: Literal["pending", "in_progress", "completed", "failed", "unknown"], label: Literal["agent message", "tool call", "tool update", "plan"])
ACPCompletion(completion: Literal["completed"], stop_reason: Literal["end_turn"], final_message: str | None, event_summaries: tuple[EventSummary, ...], changed_files: tuple[ChangedFile, ...])
BridgeResult(outcome: Literal["ok", "error"], code: str | None, result: ACPCompletion | None, artifacts: Mapping[str, str] | None)
result_payload(outcome: Literal["ok", "error"], code: str | None, result: ACPCompletion | None, artifacts: Mapping[str, str] | None) -> dict[str, object]
~~~

`agent_message` is implemented: each bounded text-chunk stream contributes one fixed-label summary and only the sanitized final text can populate `final_message`. Agent titles, plan content, tool arguments, paths, and error details never become public labels.

The constants are shared by `contracts.py`, `acp.py`, `runner.py`, and tests:

~~~text
MAX_ROOT_BYTES=4096                 MAX_PROMPT_BYTES=65536
MAX_FRAME_BYTES=262144              MAX_TRANSCRIPT_BYTES=1048576
MAX_STDERR_BYTES=262144             MAX_FINAL_MESSAGE_CHARS=8192
MAX_EVENT_SUMMARIES=128             MAX_EVENT_LABEL_CHARS=32
MAX_CHANGED_FILES=1024              MAX_CHANGED_PATH_CHARS=4096
MAX_ARTIFACT_PATH_CHARS=4096        IO_CHUNK_BYTES=8192
DEFAULT_WALL_TIMEOUT_SEC=240        CLEANUP_RESERVE_SEC=60
PROTOCOL_GRACE_SEC=5                TERM_GRACE_SEC=5
~~~

Every public string is NUL/control-free, Unicode-valid, and bounded. The sanitizer rejects or nulls credential markers (`Authorization:`, `Bearer `, `api_key=`, `xai-`, `sk-`, PEM key delimiters), oversize text, and unsafe paths. Artifact values must remain below the private run root, be absolute, and contain no NUL/newline. A secret/control/oversize test covers final text, fixed labels, changed paths, error codes, and every artifact field.

The public failure codes are exactly `INVALID_INPUT`, `INVALID_ROOT`, `INVALID_WORKTREE`, `ARTIFACT_ERROR`, `GROK_EXEC_ERROR`, `GROK_TIMEOUT`, `GROK_CANCELLED`, `GROK_EXIT_ERROR`, `ACP_NEGOTIATION_ERROR`, `ACP_CAPABILITY_ERROR`, `ACP_PROTOCOL_ERROR`, `ACP_POLICY_ERROR`, `ACP_SANDBOX_ERROR`, and `ACP_OVERFLOW_ERROR`.

## ACP v1 wire contract

ACP protocol version 1 is the JSON integer 1. The client sends `initialize` with `protocolVersion: 1`, `clientCapabilities: {}`, and `clientInfo: {name: "grokbuild-subagent", version: "1"}`. The response must have integer `protocolVersion: 1`; string `"1"` is rejected. `agentCapabilities` is optional and uses schema defaults; absence is valid because this client consumes only baseline `session/new`, `session/prompt`, `session/cancel`, and `session/update`. There is no `capabilities` alias. Optional `_meta`, `agentInfo`, and extension fields are retained privately and never gated unless required by a feature actually used.

Outgoing request IDs are unique integers. Incoming JSON-RPC RequestId values are legal integer/string/null (`integer`, `string`, or `null`). Non-null reverse IDs are tracked as `int | str`; null IDs are answered with a null-ID error exactly once and are not inserted into a set of integers. No alias or coercion is permitted. Responses require exactly one of `result` or `error`, and their ID must match one pending outgoing integer request exactly once.

`session/new` is sent after initialization with canonical `cwd` and `mcpServers: []`. The public two-tool input contract has no client-supplied MCP list, so the bridge does not claim to preserve entries that do not exist. An empty ACP list does not disable normal Grok config/plugin/project discovery; the client proves this by inspecting initialize `_meta.mcpServers`. If the metadata contains the exact name `grokbuild-subagent`, the call fails closed. Lookalikes are not removed. No global MCP, web, memory, skill, shell, edit, or subagent capability is disabled. If a future public contract adds entries, it must first implement and test the official v1 shapes: stdio `{name, command, args, env}` (all required as specified), HTTP `{type:"http", name, url, headers}`, and SSE `{type:"sse", name, url, headers}`, and wire the validated values into `session/new`; this plan does not add that input.

The prompt frame is exactly:

~~~json
{"jsonrpc":"2.0","id":2,"method":"session/prompt","params":{"sessionId":"session-001","prompt":[{"type":"text","text":"validated prompt"}]}}
~~~

Recognized updates are `agent_message_chunk`, `tool_call`, `tool_call_update`, `plan`, and `agent_thought_chunk`; only bounded text chunks and fixed protocol labels are projected. Unknown notifications and update variants are ignored after bounded private recording, regardless of prefix. Unknown optional fields and `_meta` are ignored regardless of vendor. Unknown requests with IDs receive JSON-RPC method-not-found (`-32601`) exactly once, are removed from reverse tracking, and then cause `ACP_PROTOCOL_ERROR`.

The terminal stop reasons are exact ACP v1 values: `end_turn` succeeds; `cancelled` is `GROK_CANCELLED` only when host cancellation won; `max_tokens`, `max_turn_requests`, and `refusal` are `ACP_POLICY_ERROR`; `error` or an unknown/missing value is `ACP_PROTOCOL_ERROR`. The spelling is `max_turn_requests`, never `max_turns`.

## Locked transport state machine

`acp.py` has a concrete `SessionState` enum: `NEW`, `SPAWNED`, `INITIALIZING`, `INITIALIZED`, `SESSION_CREATING`, `SESSION_READY`, `PROMPTING`, `COMPLETING`, `CANCELLING`, `CLOSING`, `CLOSED`, and `FAILED`. A single lock protects state, `terminal_winner`, pending maps, reverse IDs, and cancellation flags. The only legal transitions are:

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
FAILED -> CLOSING
CLOSING -> CLOSED
CLOSED -> (none)
~~~

`transition(new_state)` checks this table under the lock and raises a typed protocol failure for every illegal edge. `try_win_terminal(kind)` records exactly one of `completed`, `cancelled`, `failed`, or `timeout`; later response/EOF/cancel races only wake waiters and cannot replace the winner. The implementation has an exhaustive legal/illegal matrix and race tests for response-vs-cancel, EOF-vs-cancel, permission-vs-prompt response, duplicate terminal frames, and idempotent close.

The reader performs bounded chunk framing and enqueues records. A dispatcher thread drains a bounded queue for responses, notifications, and reverse requests; every callback is exception-safe. On any callback failure it atomically records one primary terminal failure, sends/removes the reverse response exactly once, wakes every pending waiter, and initiates ordered cancellation. The reader never lets an agent callback exception escape and die silently.

## Cancellation and process lifecycle

`CancellationToken` contains only a lock, a boolean, and callbacks. `cancel()` sets the flag and invokes callbacks; it never sends a signal and never knows a process group. `server.py` uses it for MCP cancellation, disconnect, and EOF. The ACP client/runner own this exact sequence when cancellation wins:

1. Under the state lock, win `terminal_winner=cancelled` once and enter `CANCELLING`.
2. If a session exists, write exactly one notification with no ID and expect no response: `{"jsonrpc":"2.0","method":"session/cancel","params":{"sessionId":"session-001"}}`.
3. Atomically answer and remove every pending permission reverse request with `{"jsonrpc":"2.0","id":<same-id>,"result":{"outcome":{"outcome":"cancelled"}}}`. Duplicate reverse requests/responses are ignored and never answered twice.
4. Wait at most `PROTOCOL_GRACE_SEC=5` for the prompt response and final updates.
5. Send process-group TERM, wait `TERM_GRACE_SEC=5`, then KILL and reap. Close pipes and join every I/O thread before the shared cleanup deadline.

If a prompt response wins before cancellation, it commits completion and cancellation performs no protocol send. If cancellation wins first, a later prompt response cannot change the public result. The sequence is tested before/after response, during a permission request, on disconnect, and on repeated cancellation; exactly one `session/cancel` notification and one reverse response are asserted.

Framing uses `os.read`/bounded chunks (`IO_CHUNK_BYTES`) and a bytearray that never exceeds `MAX_FRAME_BYTES + 1`; it never calls `readline`. A no-newline frame that crosses the bound fails immediately. Stderr draining starts concurrently at spawn, uses the same bounded chunk/deadline model, and signals the dispatcher on overflow. Reader, dispatcher, and stderr threads are joined to the shared cleanup deadline; closing a pipe is the unblock path for a never-closing peer. Tests cover oversized no-newline data, pipe-fill-before-response, never-close stderr, and a reader that ignores EOF.

## Runner, Git, artifacts, and finalization

`runner.execute` initializes every phase variable before one `try` block: `primary_failure`, `process`, `client`, `argv`, `version`, `before`, `after`, `run_dir`, `session_id`, `reader`, `stderr_reader`, and `artifact_state`. Every pre- and post-spawn operation maps to one typed failure. A non-throwing finalizer runs under the original host deadline, calls ACP cancellation before TERM/KILL, joins all threads, reaps every spawned process, and writes result/provenance only within the remaining 60-second reserve. A finalizer exception is private secondary evidence and cannot replace the primary failure; failure to finish before the host deadline is `GROK_TIMEOUT`.

The child deadline is 240 seconds, the host deadline is 300 seconds, and the fixed cleanup reserve is 60 seconds (`240 + 60 = 300`). Version probes and all pipes are bounded too; version stdout/stderr cannot allocate an unbounded capture. Phase-injection tests cover parse, root, run creation, version, Git-before, spawn, initialize, session/new, sandbox proof, prompt write, prompt response, Git-after, client close, artifact write, serialization, TERM, KILL, and reap.

Git facts are independent of ACP prose. `GitEntry` stores raw path bytes, index/worktree status, rename/copy source bytes, and a canonical operation; `GitSnapshot` stores a tuple of entries and the observed HEAD. Each snapshot runs these commands exactly once, with `cwd=canonical_root`, `LC_ALL=C`, bounded stdout, and `check=True`:

~~~text
git status --porcelain=v1 -z --untracked-files=all
git diff --name-status -z --find-renames --find-copies HEAD --
~~~

The `-z` parser consumes raw NUL-delimited bytes, handles status fields and the two-path rename/copy ordering by emitting the destination path, and treats quotes/newlines as path bytes rather than syntax. A non-UTF-8 path remains private and causes `ACP_PROTOCOL_ERROR` before public projection; it is never replacement-decoded. `derive_delta(before, after)` compares maps and reports only changes introduced after the before snapshot, including staged, unstaged, untracked, deleted, renamed, copied, conflict, quoted, and preexisting-dirty cases. The same command invocation count is asserted in tests; no claim is made without these calls.

Private run artifacts live below `$HOME/Library/Application Support/grokbuild-subagent/runs/<run-id>` with directory mode 0700 and file mode 0600: `prompt.txt`, `transcript.ndjson`, `stderr.txt`, `git-before.json`, `git-after.json`, `result.json`, and `provenance.json`. Provenance contains mode, root, argv, executable, observed version, protocol version, event counts, stop reason, exit code, and artifact names only. Public artifacts expose only bounded absolute paths under this run directory.

## MCP policy and recursion

The `.mcp.json` server remains exactly two tools, review approval `approve`, task approval `prompt`, startup timeout 30, tool timeout 300. The child receives `mcpServers: []`; this does not suppress normal Grok configuration discovery. After initialize, `_meta.mcpServers` is inspected for the exact self name and causes a fail-closed policy error. Arbitrary normal Grok MCP, web, memory, skill, shell, edit, and subagent capabilities remain enabled. This is not a claim that nonexistent client-supplied entries were preserved.

## Evidence and acceptance

All acceptance evidence is private and uncommitted. The coordinator owns `/private/tmp/grokbuild-subagent-sdd/acp-acceptance/<run-id>/` (0700) containing `base.json`, `plugin-before.json`, `plugin-after.json`, `primary-before.json`, `primary-after.json`, `remote-before.txt`, `remote-after.txt`, `tps-before.txt`, `tps-after.txt`, `approval-transcript.jsonl`, `live-review.json`, `live-task.json`, `schema-validation.log`, and `final-report.md`. The required remediation report is `/private/tmp/grokbuild-subagent-sdd/acp-plan-remediation-report.md`, owned by the remediation writer and never committed.

Before implementation, record `git -C /Users/andrewgordon/Projects/grok-codex-plugin rev-parse HEAD`, `git status --porcelain=v1 -z`, `git remote -v`, and the same status/HEAD/remote commands for the primary checkout and `/Users/andrewgordon/Documents/Local AI TPS Optimization`. Store command, UTC timestamp, exit code, stdout byte count, and SHA-256 in each JSON record. Repeat after acceptance and byte-compare before/after; any unexpected plugin, primary, remote, or TPS change fails.

The top-level coordinator, not a nested worker, invokes exactly one native `grok_task`. The authoritative approval source is the host's visible Codex transcript event stream. `approval-transcript.jsonl` must contain event 1 as the granted `grok_task` host approval with a stable sequence and timestamp, and event 2 as the bridge provenance `spawn_started_at` for the child. The file records `{event, source, kind, tool, approval, timestamp, call_id, spawn_started_at, pid}` and the counted order. Child `--always-approve`, ACP permission, or nested-worker output cannot satisfy event 1. If the host cannot expose a stable event/timestamp/sequence, acceptance is honestly `BLOCKED`; no timing inference is allowed.

Two unrelated roots are used for install visibility. The exact commands and required result fields are:

~~~text
/Applications/ChatGPT.app/Contents/Resources/codex plugin marketplace add /Users/andrewgordon/Projects/grok-codex-plugin
/Applications/ChatGPT.app/Contents/Resources/codex plugin marketplace list --json
(cd /private/tmp/grokbuild-acp-root-a && /Applications/ChatGPT.app/Contents/Resources/codex plugin list --available --json)
(cd /private/tmp/grokbuild-acp-root-b && /Applications/ChatGPT.app/Contents/Resources/codex plugin list --available --json)
~~~

The JSON evidence must show marketplace `personal`, plugin `grokbuild-subagent`, MCP server `grokbuild-subagent`, enabled tools exactly `grok_review` and `grok_task`, and approval modes `approve` and `prompt`. The MCP smoke command is `/opt/homebrew/bin/python3 scripts/mcp_smoke.py`; its result fields are `transport`, `tools`, `approval_metadata`, `acp_session`, `outcome`, and `safe_artifacts`.

Live review uses an operator-created repository outside every writable exception and records the PID proof, zero outer approvals, ACP completion, safe artifacts, and unchanged Git state. Live task uses a clean linked worktree and records exactly one outer approval, real inspect/edit/shell/test activity, ACP completion, Git delta, private artifacts, unchanged primary checkout, clean plugin checkout, no remote, and unchanged TPS. Remote side effects remain a documented limitation. No acceptance evidence is committed, pushed, or published.

## Sol finding closure ledger

| Finding | Binding closure |
|---|---|
| C1 | Delete global event-log proof; use `sandbox_pid.py`, exact PID identity, ABI gate, two passing polls, final pre-prompt poll, existing root/descendant/file and writable controls, unsandboxed task control, stale-PID/race tests, and fail-closed SPI risk. |
| C2 | Queue/dispatcher catches callback exceptions; one terminal failure winner, exact reverse response/removal, waiter wake, ordered cancellation, permission/unknown-request tests. |
| C3 | Token signals callbacks only; client sends exact notification once, cancels pending permissions, protocol grace, TERM/KILL/reap; race/disconnect tests. |
| C4 | Prep modules may coexist only unselected; one atomic cutover owns runner/server/contracts/smoke/policy/tests/docs and deletes old fixture/parser/argv paths; complete suite gates every boundary. |
| I1 | Integer protocol 1 only; optional `agentCapabilities` defaults; no alias; `max_turn_requests`; RequestId int/string/null. |
| I2 | Locked enum/table/transition function and exhaustive legal/illegal/race tests. |
| I3 | Chunk framing, concurrent stderr drain, shared deadline, bounded queues, joins, and four blocking/overflow tests. |
| I4 | One typed control flow with initialized phases, one primary failure, bounded non-throwing finalizer/reap, and phase injection tests. |
| I5 | Canonical raw-byte snapshots/deltas, before/after comparison, exact Git commands, all status/rename/copy/conflict/quoted/non-UTF8 fixtures. |
| I6 | Fixed labels and sanitization/bounds across final text, paths, errors, artifact values; secret/control/oversize tests per channel. |
| I7 | Empty `mcpServers: []` is authoritative for the current no-entry input; Grok discovery remains enabled and exact self metadata fails closed. Official shapes are required before any future entry input. |
| I8 | All bounded unknown notifications, update variants, optional fields, and `_meta` are ignored regardless of prefix; only unknown requests with IDs get method-not-found. |
| I9 | Event/private artifact paths, owners, commands, schema, before/after snapshots, exact approval event order, and honest host-evidence block are defined. |
| M1 | `artifacts: Mapping[str, str] | None` is shared exactly. |
| M2 | `agent_message` is a fixed-label bounded event, with final text separately sanitized. |
| M3 | AST/token launch checker rejects exact forbidden flags and accepts `--always-approve`; no substring test. |

The matching plan names these same modules, interfaces, constants, states, commands, and test results. Readiness requires zero Critical and zero Important findings in a fresh Sol High review.
