# GrokBuild ACP Bridge Design

Status: binding design for a trusted personal local plugin. ACP v1 is the
only production child transport and the only result path. The old plain,
JSON-stream, and prose contract is removed in the cutover; a failed ACP
exchange is a typed error and is never retried through another transport.

## Product boundary

- Production uses /opt/homebrew/bin/python3 and the Python standard library
  only.
- The public MCP surface is exactly grok_review and grok_task.
- Every MCP call starts one fresh Grok child and one fresh ACP session.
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

Both modes run this command with shell=False, cwd=canonical_root,
stdin/stdout/stderr pipes, and start_new_session=True:

~~~text
/Users/andrewgordon/.grok/bin/grok agent --no-leader --always-approve stdio
~~~

The prompt is sent over ACP, not as a command-line argument. The child
environment is an overlay of the host environment:

- Review sets GROK_SANDBOX=read-only.
- Task removes any inherited GROK_SANDBOX after the one outer approval.
- Both set GROKBUILD_SUBAGENT_CHILD=1. The parent environment is unchanged.

Review checks stderr for the exact fail-open warning
Sandbox could not be applied, continuing without sandbox and fails with
ACP_SANDBOX_ERROR if it appears. Before session/prompt, sandbox_pid.py binds
the practical check to the exact child PID. It verifies that the canonical
root is an allowed read target, that an existing file is readable, and that
root write/create plus existing-file write are denied. The probe must return
valid results twice and once immediately before prompt; child exit, identity
change, missing/invalid SPI, invalid result, or a failed check is
ACP_SANDBOX_ERROR. This is an operational filesystem check; no host,
executable, image, profile-guide, or release fingerprint table exists. It
does not claim to
restrict remote web or MCP effects.

Task validates a real canonical clean linked worktree immediately before
spawn. Review records a bounded Git status before and after and returns no
changed files; an unexpected obvious status change is an error rather than a
claim that the sandbox was safe.

## ACP client

acp.py is a small locked client, not a large protocol state machine. A lock,
events, and one terminal-winner field coordinate the reader, dispatcher,
cancellation, and close paths.

~~~python
class ACPTransport:
    def send(self, message: dict[str, object]) -> None: ...
    def receive(self, deadline: float) -> dict[str, object]: ...

class ACPClient:
    def run(self, prompt: str) -> ACPTurn: ...
    def cancel(self) -> None: ...
~~~

Transport requirements:

- NDJSON frames are read in bounded chunks; no unbounded readline or queue.
  MAX_FRAME_BYTES is 262144, MAX_TRANSCRIPT_BYTES is 1048576, and
  MAX_STDERR_BYTES is 262144.
- Outgoing integer request IDs correlate exactly once. Incoming legal
  RequestId values are integer, string, or null; values are not coerced.
- The client sends initialize with integer protocolVersion 1, then session/new
  with canonical cwd and honest mcpServers: []. It uses the returned sessionId
  for one session/prompt and session/cancel.
- InitializeResponse extension data, including any _meta value, is bounded,
  private, and ignored. No _meta.mcpServers schema or name is a dependency.
- session/update projects only fixed protocol kinds and statuses. Agent titles,
  arguments, paths, and raw update data are never public.
- A reverse permission request is answered as a typed ACP_POLICY_ERROR; it
  never creates another user approval. Unknown reverse requests receive one
  protocol response and then ACP_PROTOCOL_ERROR. Unknown notifications are
  ignored after bounded private recording.
- The client emits at most one terminal result and at most one
  session/cancel notification. Cancellation, disconnect, timeout, EOF, and
  dispatcher errors wake all waiters and close exactly once.
- stderr is drained concurrently. The cleanup path sends session/cancel,
  waits up to five seconds clipped to the host deadline, sends TERM, waits up
  to five more clipped seconds, then sends KILL if needed and always reaps.

The child deadline is start+240 seconds and the host deadline is start+300
seconds. No operation opens a second window; all grace and joins use remaining
host time.

## Public result and private artifacts

The result is a small JSON-safe object:

~~~json
{
  "outcome": "ok",
  "code": null,
  "result": {
    "stop_reason": "end_turn",
    "final_message": "bounded sanitized text or null",
    "event_summaries": [
      {"kind": "tool_call", "status": "completed"}
    ],
    "changed_files": [{"path": "target.txt", "kind": "modified"}]
  },
  "artifacts": {"result": "/.../result.json"}
}
~~~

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
ACP_OVERFLOW
~~~

Run artifacts stay under
$HOME/Library/Application Support/grokbuild-subagent/runs. Each run directory
is mode 0700; prompt.txt, transcript.ndjson, stderr.txt, provenance.json, and
result.json are mode 0600. Only safe private artifact paths are returned.
Raw frames, tool input/output, child output, environment values, secrets,
session IDs, and thoughts never cross the MCP boundary. Public text and paths
are UTF-8/control-safe and bounded (prompt 65536 bytes, final message 8192
characters, 128 event summaries, 1024 changed files).

## Recursion guard

bridge.server checks GROKBUILD_SUBAGENT_CHILD before reading stdin or serving
initialize, tools/list, or tools/call. When present it writes the fixed
ACP_POLICY_ERROR message to stderr, writes no JSON to stdout, and exits 78.
This inherited marker is the only recursion proof. It works for alternate
self-server names and does not filter unrelated MCP servers or depend on
Grok metadata.

## Acceptance boundary

Implementation has exactly three gates, detailed in the paired plan:

1. Build isolated ACP and PID modules plus a fake peer while current
   production stays selected and the full suite remains green.
2. Make one atomic production cutover, selecting ACP only and deleting the
   old command/parser/report/fake paths in that same commit.
3. Reinstall and run normal live review/task acceptance. Keep one private
   Markdown report plus the normal run artifacts. Manually record observed
   review approvals=0 and task approvals=1; if the host does not visibly show
   the task approval, report BLOCKED rather than infer it.

Live task uses an operator-created clean linked-worktree fixture. The task
changes only target.txt, runs verify.py, and the operator checks the result.
The plugin never creates or cleans that fixture. No additional product code is
added unless live acceptance exposes a real defect.
