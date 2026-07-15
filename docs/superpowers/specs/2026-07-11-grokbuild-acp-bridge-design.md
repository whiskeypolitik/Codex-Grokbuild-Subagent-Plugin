# GrokBuild ACP Bridge Design

Status: binding design for a trusted personal local plugin. ACP v1 is the
only production child transport and the only result path. The old plain,
JSON-stream, and prose contract is removed in the cutover; a failed ACP
exchange is a typed error and is never retried through another transport.

## Product boundary

- Production starts through the plugin-local POSIX launcher `./scripts/launch_server.sh`, which selects executable Python 3.10+ in the exact order `GROKBUILD_PYTHON`, `/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, `/usr/bin/python3`, then `PATH` `python3`; production code imports only the Python standard library.
- The public MCP surface is exactly grok_review and grok_task.
- Each accepted run that reaches launch starts one fresh Grok child and
  attempts one fresh ACP session.
- grok_review has zero outer approval prompts. grok_task has exactly one outer
  approval before spawn. The child then runs with --always-approve.
- Grok keeps its complete normal capability surface. The bridge adds no
  tool allow/deny filters, capability-disabling flags, hooks, or turn cap.
- The bridge does not create, clean, reset, stash, delete, or promote
  worktrees. A task root must already be a clean linked worktree.

The remediation writer is Luna Max. Sol High performs the independent review.
Terra is not used. No remote, push, PR, publication, or old TPS tree is in
scope.

Wire behavior follows the official ACP v1 schema at commit
71f3a052169a23ddfa77f5c4f3120c0f860e33ca and its initialization, session,
prompt, tool-call, cancellation, and transport guidance.

## Launch and safety

The plugin-local `.mcp.json` invokes `./scripts/launch_server.sh` with `cwd: .` and no machine-specific Python arguments. The launcher preserves cwd and inherited environment, reads only an optional absolute `GROKBUILD_PYTHON`, checks the exact Python candidate order above, fails before MCP startup with a concise nonzero stderr message when no candidate is compatible, and executes `python -m bridge.server` with `exec`.

Both modes run `str(Path.home() / ".grok/bin/grok") agent --no-leader --always-approve stdio` with `shell=False`, `cwd=canonical_root`, stdio pipes, and `start_new_session=True`. The prompt is sent over ACP, not as a command-line argument. `runner.py` never searches `PATH` for Grok and accepts no Grok override.

The child environment is an overlay of the host environment:

- Review sets GROK_SANDBOX=read-only.
- Task removes any inherited GROK_SANDBOX after the one outer approval.
- Both set GROKBUILD_SUBAGENT_CHILD=1. The parent environment is unchanged.

Review requires `canonical_root` to be the canonical Git worktree top level of
an existing worktree. The worktree need not be clean. A non-Git directory, a Git
subdirectory, and an empty worktree fail `INVALID_ROOT`. From one bounded
`git ls-files -z --cached` result from `canonical_root`, sort tracked paths by
their raw path bytes and choose the first path that resolves inside the root
to an existing regular file (not a directory or symlink). If there is no such
probe file, fail `INVALID_ROOT`.

The Git output bounds are `MAX_GIT_INVENTORY_BYTES = 4_194_304` for `git ls-files -z --cached` and `MAX_GIT_STATUS_BYTES = 4_194_304` for `git status --porcelain=v1 -z --untracked-files=all`. Each Git helper drains stdout and stderr incrementally with a cap+1 sentinel; it never performs an unbounded read or buffers an arbitrary repository result. If either stream exceeds its bound, the helper terminates and reaps the Git child, discards partial bytes, and returns the single typed `OUTPUT_OVERFLOW` failure. Exactly-bound output succeeds, one byte over fails, and no partial public result is emitted.

Review checks stderr for the exact fail-open warning
`Sandbox could not be applied, continuing without sandbox` and fails with
`ACP_SANDBOX_ERROR` if it appears. It captures the exact bounded bytes from
`git -C canonical_root status --porcelain=v1 -z --untracked-files=all` before
spawn and after cleanup; any byte difference is a secondary mutation failure,
not sandbox proof, and maps to `ACP_SANDBOX_ERROR`. Review always returns
`changed_files: []` when the bytes match.

Before prompt, `sandbox_pid.py` runs exactly three checks, in this order: (1)
after the initialize response and before `session/new` (the child PID was
captured at spawn), (2) after the `session/new` response, and (3) immediately
before session/prompt.
Every check
binds the same live child PID and verifies that the canonical root is an
allowed read target, the selected tracked probe file is readable, root
create/write is denied, and tracked probe-file write is denied. Child exit,
identity change, missing/invalid SPI, invalid result, or a failed predicate is
`ACP_SANDBOX_ERROR`. This is an operational filesystem check; no host,
executable, image, profile-guide, or release fingerprint table exists. It
does not claim to restrict remote web or MCP effects.

Task validates a real canonical clean linked worktree immediately before
spawn. The bridge never creates, cleans, or promotes either mode's worktree.

## ACP client

acp.py is a small locked client, not a large protocol state machine. A lock,
events, and one terminal-winner field coordinate synchronous stdout reads, the
one stderr reader thread, cancellation, and close paths.

~~~python
class ACPTransport:
    def send(self, message: dict[str, object]) -> None: ...
    def receive(self, timeout: float | None = None) -> dict[str, object]: ...

class ACPClient:
    def run(self, prompt: str) -> ACPTurn: ...
    def cancel(self) -> None: ...
~~~

Transport requirements:

- NDJSON frames are read in bounded chunks; no unbounded readline or queue.
  `MAX_PROMPT_BYTES` is 33554432, exactly half of `MAX_FRAME_BYTES` at
  67108864. `MAX_TRANSCRIPT_BYTES` is 1073741824 and is one shared lifecycle
  budget charged once for each outgoing frame byte, incoming frame byte, and
  stderr byte. Storage grows only with observed bytes; no maximum-sized buffer
  is preallocated. There is no independent stderr, final-message, or
  event-summary count cap. A frame or shared lifecycle overflow maps to
  `OUTPUT_OVERFLOW`; malformed known data remains `ACP_PROTOCOL_ERROR`.
- Outgoing JSON uses `ensure_ascii=False` and is encoded directly as UTF-8.
- Every request, response, and notification frame carries
  `"jsonrpc":"2.0"`. Outgoing request IDs are the integers 1, 2, and 3 for
  initialize, session/new, and session/prompt. Incoming `RequestId` values
  are only JSON null, an int64 integer, or a string; booleans, fractional
  numbers, out-of-range integers, and other types are rejected. The core
  initialize, session/new, and session/prompt responses must echo the exact
  integer IDs 1, 2, and 3 respectively and carry an object `result` that then
  passes method-specific validation; core IDs are never coerced. While waiting
  for a core response, the client also accepts and ignores each novel
  non-reserved string-ID response with an object `result` once. That extension
  response need not correspond to an outgoing bridge request. Reserved core
  IDs (integer or string forms of 1, 2, or 3) used as extension responses,
  non-string extension IDs, reused extension IDs, an `error`, or a
  missing/non-object extension `result` are `ACP_PROTOCOL_ERROR`.
- The exact wire fixtures are:

  ~~~json
  {"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":1,"clientCapabilities":{"fs":{"readTextFile":false,"writeTextFile":false},"terminal":false},"clientInfo":{"name":"grokbuild-subagent","version":"0.1.0"}}}
  {"jsonrpc":"2.0","id":2,"method":"session/new","params":{"cwd":"/fixture/repo","additionalDirectories":[],"mcpServers":[]}}
  {"jsonrpc":"2.0","id":3,"method":"session/prompt","params":{"sessionId":"session-1","prompt":[{"type":"text","text":"inspect target"}]}}
  {"jsonrpc":"2.0","method":"session/update","params":{"sessionId":"session-1","update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"done"}}}}
  {"jsonrpc":"2.0","method":"session/cancel","params":{"sessionId":"session-1"}}
  ~~~

  The exact fake-peer response fixtures are
  `{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":1}}`,
  `{"jsonrpc":"2.0","id":2,"result":{"sessionId":"session-1"}}`,
  and `{"jsonrpc":"2.0","id":3,"result":{"stopReason":"end_turn"}}`.
  The client requires the initialize response protocolVersion to be the
  integer 1 and validates every core or extension response under the rules
  above before using or ignoring its result.
  `additionalDirectories` is always the empty array and `mcpServers` is
  always the honest empty array; the returned session ID is used unchanged.
- An agent update is the exact notification shape
  `{"jsonrpc":"2.0","method":"session/update","params":{"sessionId":"session-1","update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"done"}}}}`.
  A permission request fixture is
  `{"jsonrpc":"2.0","id":"permission-1","method":"session/request_permission","params":{"sessionId":"session-1","toolCall":{"toolCallId":"tool-1"},"options":[{"optionId":"allow","name":"Allow once","kind":"allow_once"}]}}`.
  It is a request with the same JSON-RPC envelope and a
  legal request ID. After sending exactly one session/cancel, the client
  answers that ID exactly once with the legal ACP result
  `{"jsonrpc":"2.0","id":"permission-1","result":{"outcome":{"outcome":"cancelled"}}}`
  (the echoed ID can also be an integer or null). It then accepts bounded
  post-cancel session/update notifications until the original prompt
  response or the clipped protocol grace, returns public `ACP_POLICY_ERROR`,
  and cleans up. It never creates another approval. Unknown reverse requests
  receive one JSON-RPC error response with the echoed ID and then
  `ACP_PROTOCOL_ERROR`. The implementation at commit `d944959` also requires
  a nonempty `sessionId` equal to the established active session and accepts
  `session/request_permission` only while the prompt is in flight; pre-session
  or null-session requests are `ACP_PROTOCOL_ERROR` and never proceed to a
  `session/prompt` or cancellation response.
- InitializeResponse extension data, including any _meta value, is bounded,
  private, and ignored. No _meta.mcpServers schema or name is a dependency.
- `session/update` projects only these safe mappings: `agent_message_chunk`
  becomes `EventSummary(kind="agent_message", status="unknown")`, `plan`
  becomes `EventSummary(kind="plan", status="unknown")`, `tool_call` becomes
  `EventSummary(kind="tool_call", status=official_status)`, and
  `tool_call_update` becomes `EventSummary(kind="tool_update", status=official_status)`.
  Tool status is copied only from the official enum
  `pending|in_progress|completed|failed`; an omitted or null tool status maps
  to `unknown`, and any other value is `ACP_PROTOCOL_ERROR`. Final-message
  text is the bounded concatenation of only `text` values in
  `agent_message_chunk` content blocks. Agent titles, plan entries, tool
  titles, locations, rawInput, rawOutput, arguments, and all other update data
  are discarded from the public projection.
- Unknown extension notifications are ignored after bounded private
  recording; malformed known frames and invalid session/update discriminators
  are typed `ACP_PROTOCOL_ERROR` failures. Oversized frames and shared
  ACP/stderr lifecycle overflow map to `OUTPUT_OVERFLOW`.
- The client emits at most one terminal result and at most one
  session/cancel notification. Cancellation, disconnect, EOF, and
  dispatcher errors wake all waiters and enter the one cleanup path.
- That cleanup path is universal. On a successful prompt response it never
  sends session/cancel: it closes child stdin, gives the child a brief wait
  within the bounded cleanup window, sends TERM to the
  process group if the child or a descendant stays open, sends KILL if still
  needed, attempts a wait/reap when the cleanup window remains, joins the one
  stderr reader thread within that window, then closes the streams. On every
  non-success outcome, it sends session/cancel once when a session exists,
  waits for clipped protocol grace, then follows the same close-stdin, signal,
  bounded wait/reap, stderr-join, and stream-close path. The cleanup window
  starts when cancellation or completion begins, never when work starts.
  stdout is read synchronously by the caller; descendants are handled through
  process-group signaling, not watcher threads.
- stderr is drained concurrently. Within the cleanup window, cleanup
  tests observe the process group and descendant gone, pipes closed, and the
  stderr reader joined. At the exact expired-budget edge, cleanup still closes
  streams and signals the process group, but wait/reap and join receive no
  extra time; it does not guarantee completed reap, thread exit, or pipe removal
  before return.

Grok work has no fixed plugin work deadline, and the MCP server waits for
completion unless the caller explicitly cancels or disconnects. Cleanup remains
bounded, but its clock starts only when cancellation or completion begins. The
manifest keeps `startup_timeout_sec` at 30 seconds. Codex currently exposes
only a finite numeric `tool_timeout_sec` override; omitting it restores the
host's finite default. `.mcp.json` uses `3155760000` seconds (100 years) only
as a host-compatibility override; it is not a plugin work deadline.

## Public result and private artifacts

The result is a small JSON-safe object:

~~~json
{
  "outcome": "ok",
  "code": null,
  "result": {
    "stop_reason": "end_turn",
    "final_message": "bounded agent_message_chunk text or null",
    "event_summaries": [
      {"kind": "tool_call", "status": "completed"}
    ],
    "changed_files": [{"path": "target.txt", "kind": "modified"}]
  },
  "artifacts": {"result": "/.../result.json"}
}
~~~

The `artifacts` mapping is intentionally abbreviated in this example; a
successful result returns safe paths for `run_dir`, `prompt`, `transcript`,
`stderr`, `provenance`, and `result`.

Event kinds are agent_message, tool_call, tool_update, and plan. Statuses are
pending, in_progress, completed, failed, and unknown. Labels are fixed
protocol-derived strings; agent-controlled titles and arguments never appear.
Review always returns changed_files as an empty list. Task derives changed
paths after completion directly from one bounded
git status --porcelain=v1 -z --untracked-files=all run. NUL-delimited paths
are parsed safely; rename records may expose the destination only. No content
or index identity map, rename/copy provenance, conflict-stage record, or
non-UTF-8 delta is built.

The concise failure set is:

~~~text
INVALID_INPUT
INVALID_ROOT
INVALID_WORKTREE
ARTIFACT_ERROR
GROK_EXEC_ERROR
GROK_TIMEOUT
GROK_CANCELLED
GROK_EXIT_ERROR
ACP_PROTOCOL_ERROR
ACP_POLICY_ERROR
ACP_SANDBOX_ERROR
OUTPUT_OVERFLOW
~~~

Run artifacts stay under
$HOME/Library/Application Support/grokbuild-subagent/runs. Each run directory
is mode 0700; prompt.txt, transcript.ndjson, stderr.txt, provenance.json, and
result.json are mode 0600. Only safe private artifact paths are returned.
Raw frames, tool input/output, environment fields, session IDs, and thoughts
are not exposed directly through MCP. The result is a bounded semantic
projection: `final_message` forwards only text from `agent_message_chunk`
content; fixed event labels/statuses and changed paths are emitted; and agent
titles, arguments, locations, rawInput, rawOutput, and other update data are
discarded. Because the final text is forwarded rather than comprehensively
redacted, Grok may repeat sensitive prompt, repository, or environment content.
Public text and paths are UTF-8/control-safe. Prompts are bounded at 33554432
UTF-8 bytes, frames at 67108864 bytes, and the shared ACP/stderr lifecycle at
1073741824 bytes. Final messages and event summaries have no independent count
cap; changed files remain bounded at 1024. Public text validation rejects a
small credential-marker list, which is a guard rather than an absolute
no-secrets guarantee.

## Recursion guard

bridge.server checks for a nonempty `GROKBUILD_SUBAGENT_CHILD` value before
reading stdin or serving initialize, tools/list, or tools/call. When the marker
is nonempty it writes the fixed ACP_POLICY_ERROR message to stderr, writes no
JSON to stdout, and exits 78; an unset or empty value does not trigger the
guard. This inherited marker is the only recursion proof. It works for
alternate self-server names and does not filter unrelated MCP servers or
depend on Grok metadata.

## Acceptance boundary

Implementation has exactly three gates, detailed in the paired plan:

1. Build isolated ACP and PID modules plus a fake peer while current
   production stays selected and the full suite remains green. Gate 1/2 tests
   and smoke must include a successful fake peer that deliberately keeps its
   stdin/stdout open after the prompt response and spawns a descendant that
   stays open; the cleanup-window assertions require the process group,
   descendant, and pipes gone after the call, the one stderr reader thread
   joined, stdout read synchronously, and no watcher threads created.
2. Make one atomic production cutover, selecting ACP only and deleting the
   old command/parser/report/fake paths in that same commit.
3. Verify portable packaging with focused launcher/metadata tests, policy, MCP smoke, plugin validation, and the remote macOS offline suite. No live Grok acceptance is required for this portability-only change. The earlier ACP Gate 3 live review/task exercise is ACP-cutover evidence, not a public-readiness gate. The independent implementation review must emit the exact `RUNTIME_SEMANTIC_CHANGE`, `PORTABILITY_ONLY`, `SEMANTIC_CATEGORIES`, and `NATIVE_DECISION` fields; native acceptance is authorized only for `RUNTIME_SEMANTIC_CHANGE: YES`, `PORTABILITY_ONLY: NO`, a non-`NONE` category, written rationale, and bounded scope. A portability-only diff records `NATIVE_DECISION: NOT_RUN`; missing or contradictory fields are `NATIVE_DECISION: BLOCKED`.

ACP-cutover evidence (non-mandatory for this portability slice): Live task uses an operator-created clean linked-worktree fixture. The task
changes only target.txt, runs verify.py, and the operator checks the result.
The plugin never creates or cleans that fixture. No additional product code is
added unless live acceptance exposes a real defect.
