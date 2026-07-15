# GrokBuild ACP Bridge Implementation Plan

This plan implements the paired ACP design in exactly three gates. It is
TDD-oriented, keeps the production bridge unchanged until the cutover, and
uses the plugin-local POSIX launcher and Python 3.10+ standard-library code.

The implementation writer is Luna Max. Sol High is the independent reviewer.
Terra is not used. The coordinator records the reviewed documentation HEAD
before implementation; no commit hash is assumed by this plan.

Use the official ACP v1 schema at commit
[`71f3a052169a23ddfa77f5c4f3120c0f860e33ca`](https://github.com/agentclientprotocol/agent-client-protocol/commit/71f3a052169a23ddfa77f5c4f3120c0f860e33ca)
for protocol fixtures and review: [`schema/v1/schema.json`](https://github.com/agentclientprotocol/agent-client-protocol/blob/71f3a052169a23ddfa77f5c4f3120c0f860e33ca/schema/v1/schema.json)
and [`schema/v1/meta.json`](https://github.com/agentclientprotocol/agent-client-protocol/blob/71f3a052169a23ddfa77f5c4f3120c0f860e33ca/schema/v1/meta.json).

## Shared contract

- ACP v1 over stdio is the sole production child path. Each accepted run that
  reaches launch gets one fresh Grok child and attempts one fresh ACP session;
  an ACP failure is never retried through another transport.
- The public surface remains exactly grok_review and grok_task. Source
  approval metadata remains review=approve (zero outer prompts) and
  task=prompt (one outer approval). The task child is launched with
  --always-approve.
- The child command is `str(Path.home() / ".grok/bin/grok") agent --no-leader --always-approve stdio`.
  Review sets GROK_SANDBOX=read-only; task removes inherited GROK_SANDBOX.
  Both pass GROKBUILD_SUBAGENT_CHILD=1 only in the child environment overlay.
  No tool filters, capability disablers, or turn cap are added.
- Review requires a canonical Git worktree top level (it need not be clean),
  chooses the first existing regular tracked file by raw-byte order from one
  bounded `git ls-files -z --cached` result, and fails `INVALID_ROOT` for a
  non-Git/subdirectory/empty root or no probe file. It performs the exact
  three PID-bound sandbox checks described in the design and rejects the known
  fail-open warning. Missing or invalid sandbox-check results are
  `ACP_SANDBOX_ERROR`. Task starts only from a canonical clean linked
  worktree. No host, executable, image, profile-guide, or release fingerprint
  table is maintained.
- The Git helper bounds are `MAX_GIT_INVENTORY_BYTES = 4_194_304` for `git ls-files -z --cached` and `MAX_GIT_STATUS_BYTES = 4_194_304` for `git status --porcelain=v1 -z --untracked-files=all`. Read every helper stdout/stderr stream incrementally with cap+1 detection; never buffer unbounded output. On overflow, terminate and reap the Git child, discard partial bytes, and emit only `OUTPUT_OVERFLOW` with no partial public result. Exactly-bound output succeeds; one byte over fails.
- ACP child work stops at start+240 seconds, and its child-lifecycle cleanup
  budget ends at start+300 seconds. Protocol and TERM grace, process waits, and
  the stderr join are clipped to the remaining lifecycle budget. At the exact
  expired-budget edge, cleanup closes streams and signals the process group but
  does not guarantee completed reap, thread exit, or pipe removal. This budget
  is not a whole-call deadline: post-ACP Git/status capture, result projection,
  and artifact writes may finish later.
- Artifacts are private mode-0700 directories and mode-0600 files. Public
  results contain validated `agent_message_chunk` text forwarded without
  comprehensive redaction, fixed-label protocol-derived event summaries,
  changed paths for task, and safe artifact paths.
- Changed paths come only from bounded
  `git status --porcelain=v1 -z --untracked-files=all` after the task. Parse
  NUL-delimited paths safely; a rename may expose only its destination.
  Review captures the exact bounded status bytes before spawn and after
  cleanup and compares them byte-for-byte as a secondary mutation check;
  sandbox evidence remains primary. Review returns no changed files only when
  those bytes match. Do not create content/index identity maps or extra
  provenance records.
- Every ACP frame contains `"jsonrpc":"2.0"`. Use exact fixtures for
  initialize (request ID 1, integer protocolVersion 1), session/new (request
  ID 2, canonical cwd, `additionalDirectories: []`, `mcpServers: []`),
  session/prompt (request ID 3, the returned session ID, and exactly
  `prompt: [{"type":"text","text": prompt}]`), session/update, and
  session/cancel. Core `initialize`, `session/new`, and `session/prompt`
  responses must echo the exact integer IDs 1/2/3 respectively and carry
  object results; require the initialize response protocolVersion to equal
  integer 1. Accept only null/int64/string incoming `RequestId` values and
  reject booleans,
  fractional numbers, and out-of-range integers. While awaiting a core
  response, accept and ignore each novel non-reserved string-ID response with
  an object result once; it need not correspond to an outgoing bridge request.
  Reserved/reused/invalid extension IDs, an error, or a missing/non-object
  extension result are `ACP_PROTOCOL_ERROR`.
- Map `agent_message_chunk` and `plan` to fixed-status `unknown` summaries;
  copy tool status only from `pending|in_progress|completed|failed` (missing
  or null becomes `unknown`); and build final_message only by bounded
  concatenation of text in `agent_message_chunk` content. Never expose titles,
  plan entries, paths, arguments, rawInput, or rawOutput. Only a reverse
  `session/request_permission` received while the prompt is in flight and
  carrying a nonempty `sessionId` equal to the established active session gets
  one legal cancelled result with the exact request ID, one session/cancel,
  bounded post-cancel updates, then public `ACP_POLICY_ERROR`. Pre-session,
  null-session, mismatched-session, and out-of-scope requests fail closed with
  `ACP_PROTOCOL_ERROR`.
- Any ACP frame, transcript, stderr, or semantic-projection bound overflow is
  the same `OUTPUT_OVERFLOW` code used by the Git helpers; malformed known
  frames and invalid update discriminators remain `ACP_PROTOCOL_ERROR`.
- Failure codes are INVALID_INPUT, INVALID_ROOT, INVALID_WORKTREE,
  ARTIFACT_ERROR, GROK_EXEC_ERROR, GROK_TIMEOUT, GROK_CANCELLED,
  GROK_EXIT_ERROR, ACP_PROTOCOL_ERROR, ACP_POLICY_ERROR,
  ACP_SANDBOX_ERROR, and OUTPUT_OVERFLOW.
- No remote, push, PR, publication, or changes to the old TPS tree are
  allowed.

## File ownership

Gate 1 owns only:

~~~text
plugins/grokbuild-subagent/bridge/acp.py
plugins/grokbuild-subagent/bridge/sandbox_pid.py
plugins/grokbuild-subagent/tests/fixtures/fake_grok_acp.py
plugins/grokbuild-subagent/tests/test_acp.py
plugins/grokbuild-subagent/tests/test_sandbox_pid.py
~~~

Gate 2 owns the atomic cutover:

~~~text
plugins/grokbuild-subagent/bridge/acp.py
plugins/grokbuild-subagent/bridge/sandbox_pid.py
plugins/grokbuild-subagent/bridge/contracts.py
plugins/grokbuild-subagent/bridge/runner.py
plugins/grokbuild-subagent/bridge/server.py
plugins/grokbuild-subagent/scripts/mcp_smoke.py
plugins/grokbuild-subagent/scripts/check_plugin_policy.py
plugins/grokbuild-subagent/README.md
plugins/grokbuild-subagent/.mcp.json
plugins/grokbuild-subagent/.codex-plugin/plugin.json
plugins/grokbuild-subagent/tests/fixtures/fake_grok_acp.py
plugins/grokbuild-subagent/tests/fixtures/codex-mcp-get.json
plugins/grokbuild-subagent/tests/test_acp.py
plugins/grokbuild-subagent/tests/test_sandbox_pid.py
plugins/grokbuild-subagent/tests/test_contracts.py
plugins/grokbuild-subagent/tests/test_runner.py
plugins/grokbuild-subagent/tests/test_server.py
plugins/grokbuild-subagent/tests/test_docs.py
plugins/grokbuild-subagent/tests/test_plugin_metadata.py
plugins/grokbuild-subagent/tests/fixtures/fake_grok.py (delete)
~~~

No other source, fixture, metadata, or documentation path is changed by the
implementation gates.

## Gate 1 — isolated ACP client and sandbox probe

Commit boundary: feat: add isolated ACP client and sandbox probe.

### TDD sequence

1. Add the focused tests and fake peer in the Gate 1 ownership list. Run:

~~~text
cd plugins/grokbuild-subagent
python3 -m unittest -v tests.test_acp tests.test_sandbox_pid
~~~

The RED run must fail on assertions or missing owned modules; the current
production suite must not be changed or made to depend on these modules.

2. Implement the smallest usable interfaces:

~~~python
class ACPTransport:
    def send(self, message: dict[str, object]) -> None: ...
    def receive(self, deadline: float) -> dict[str, object]: ...

class ACPClient:
    def run(self, prompt: str) -> ACPTurn: ...
    def cancel(self) -> None: ...

class SandboxProbe:
    def check(self, pid: int, root: str, existing_file: str) -> None: ...
~~~

Use a lock/event for lifecycle ownership. Correlate exact JSON-RPC IDs,
including null/int64/string acceptance and bool/fractional rejection, bound
NDJSON frames, drain stderr, and guarantee one terminal result and at most one
session/cancel notification. Assert the exact fixtures, with
`"jsonrpc":"2.0"` on every frame:

~~~json
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":1,"clientCapabilities":{"fs":{"readTextFile":false,"writeTextFile":false},"terminal":false},"clientInfo":{"name":"grokbuild-subagent","version":"0.1.0"}}}
{"jsonrpc":"2.0","id":2,"method":"session/new","params":{"cwd":"/fixture/repo","additionalDirectories":[],"mcpServers":[]}}
{"jsonrpc":"2.0","id":3,"method":"session/prompt","params":{"sessionId":"session-1","prompt":[{"type":"text","text":"inspect target"}]}}
{"jsonrpc":"2.0","method":"session/update","params":{"sessionId":"session-1","update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"done"}}}}
{"jsonrpc":"2.0","method":"session/cancel","params":{"sessionId":"session-1"}}
{"jsonrpc":"2.0","id":"permission-1","result":{"outcome":{"outcome":"cancelled"}}}
~~~

Require exact integer response-ID echo for initialize/session/new/prompt and
exact request-ID echo in the permission response, require initialize
`result.protocolVersion == 1`, and reject any mismatched core ID or protocol
version. Accept and ignore each novel non-reserved string-ID response with an
object result once while awaiting a core response, even without a matching
outgoing bridge request; reject reserved, reused, invalid, error, missing, or
non-object extension responses. Project the update fixture to
`agent_message/unknown` and `final_message == "done"`; project `plan` to
`plan/unknown`; project both `tool_call` and `tool_call_update` with tool status
copied only from the official enum, with missing or null mapping to `unknown`;
and never project titles, plan entries, paths,
arguments, rawInput, or rawOutput. A reverse permission request sends one
`session/cancel`, answers its ID once with the legal cancelled result, accepts
bounded post-cancel updates until the prompt response or grace, and then
returns `ACP_POLICY_ERROR`.
Unknown extension fields/notifications are ignored only after bounded private
recording; malformed known frames and invalid update discriminators are typed
`ACP_PROTOCOL_ERROR` failures.

The ordinary-budget cleanup test matrix covers successful response,
cancellation, disconnect, timeout, EOF, and dispatcher failure. The successful
fake peer deliberately keeps stdin/stdout open after its prompt response and
spawns a descendant; assert no process-group member, descendant, or pipe survives and
the one stderr reader thread is joined; stdout is read synchronously and no
watcher threads are created. Non-success tests assert one cancel only when a
session exists, clipped grace, close, TERM/KILL fallback, reap, and joins.

Sandbox tests use stubs for the ctypes boundary. They cover exactly three
checkpoints—after the initialize response and before `session/new`, after the
`session/new` response, and immediately before `session/prompt`—and at each
checkpoint assert same live PID, root read allowed, tracked probe-file read
allowed, root create/write denied, and tracked probe-file write denied. They
also cover canonical Git root,
deterministic tracked-file selection, non-Git/empty/no-file invalid roots,
bounded status bytes, fail-open warning handling, missing/invalid SPI, invalid
returns, and child exit. They do not pin host identity or release data.
For both inventory and status, inject output exactly at the named cap and at
cap+1; assert exact-bound success, one-byte-over `OUTPUT_OVERFLOW`, Git-child
termination/reap, discarded partial bytes, and no partial public result.

3. Make the fake peer exercise initialize, session/new, session/prompt,
   session/update, session/cancel, permission, malformed/oversized input,
   stderr backpressure, timeout, disconnect, a non-default session ID, and a
   successful prompt whose peer and descendant stay open until cleanup. It
   emits no old report format.

4. Run the focused tests again and the diff check:

~~~text
cd plugins/grokbuild-subagent
python3 -m unittest -v tests.test_acp tests.test_sandbox_pid
git diff --check
~~~

Expected result: the ordinary-budget focused tests exit 0 with OK, no hanging
child/thread remains, and diff-check is clean. Commit only the five Gate 1
paths. The production server, contracts, runner, smoke, policy, README,
metadata, and old fake peer remain untouched and still use the pre-cutover
behavior.

## Gate 2 — one atomic production cutover

Commit boundary: feat: replace Grok child bridge with ACP v1.

Do not select ACP in an intermediate commit. First add RED tests in the
Gate 2 test owners, then implement all production, smoke, policy, README,
metadata, and fixture changes before the single GREEN commit.

### Contracts and runner

Replace the old report contract with these small typed values:

~~~python
ChangedFile(path: str, kind: Literal["added", "modified", "deleted", "renamed", "untracked"])
EventSummary(
    kind: Literal["agent_message", "tool_call", "tool_update", "plan"],
    status: Literal["pending", "in_progress", "completed", "failed", "unknown"],
)
ACPTurn(stop_reason: str, final_message: str | None,
        event_summaries: tuple[EventSummary, ...])
ACPCompletion(stop_reason: str, final_message: str | None,
              event_summaries: tuple[EventSummary, ...],
              changed_files: tuple[ChangedFile, ...])
BridgeResult(outcome: Literal["ok", "error"], code: str | None,
             result: ACPCompletion | None, artifacts: Mapping[str, str] | None)
~~~

Enforce bounds for root (4096 bytes), UTF-8 prompt (33554432 bytes, exactly half
the 67108864-byte frame bound), and changed files (1024). Encode outgoing JSON
with `ensure_ascii=False`. Charge outgoing frame bytes, incoming frame bytes,
and stderr bytes exactly once against one demand-grown 1073741824-byte shared
lifecycle budget. Do not preallocate the maximum, and do not impose independent
stderr, final-text, or event-summary count caps. Reject NUL, control, invalid
UTF-8, credential markers, unsafe artifact paths, frame overflow, and shared
lifecycle overflow. Keep the artifacts type exactly Mapping[str, str] | None.

runner.py must:

1. Validate input and a canonical root. Review requires the canonical top
   level of a Git worktree, chooses the first existing regular tracked probe
   file from one bounded sorted `git ls-files -z --cached` result, and fails
   `INVALID_ROOT` for non-Git, subdirectory, empty, or no-file roots. Review
   need not be clean. Task requires a real clean linked worktree immediately
   before spawn.
2. Create the private run directory and prompt artifact, derive the absolute
   child deadline and ACP child-lifecycle cleanup budget from one monotonic
   start, and launch the exact ACP command/environment from the shared
   contract.
3. Run ACP initialize/session/new/prompt/update, perform exactly three review
   sandbox checks (after the initialize response and before `session/new`,
   after the `session/new` response, and immediately before
   `session/prompt`), and map stop reasons to one public completion. Each
   check verifies the same live PID, root/probe-file reads allowed, and root
   create/write and probe-file write denied. Use one lock/event ownership path
   for cancel, disconnect, timeout, close, and reverse requests.
4. Read stdout synchronously in bounded chunks and drain stderr in one bounded
   reader thread. Use one universal cleanup path: on success, do not send
   session/cancel; close stdin, TERM/KILL the process group if the child or a
   descendant stays open, and attempt wait/reap and the stderr-reader join
   within the remaining ACP child-lifecycle budget. On non-success, send
   session/cancel once when a session exists, wait clipped protocol grace, then
   follow that same close, signal, bounded wait/reap, and bounded join path.
   Descendants are handled through process-group signaling; no watcher threads
   are created. No extra wait/join budget opens at start+300: at the exact
   expired-budget edge, streams close and the process group is signaled, but
   completed reap, thread exit, and pipe removal are not guaranteed before
   return. Step 5 post-ACP work may finish later than start+300.
5. For task, derive changed files from one post-run
   git status --porcelain=v1 -z --untracked-files=all. For review, compare
   the exact bounded porcelain-v1-z status bytes captured before spawn and
   after cleanup as a secondary mutation check (sandbox remains primary), and
   return an empty changed_files list only when they match. Write provenance
   and result privately, then serialize only the safe result.
   A helper overflow terminates/reaps its Git child, discards partial bytes,
   returns only `OUTPUT_OVERFLOW`, and prevents any partial public result.

server.py keeps exactly two MCP tools and the inherited marker guard. It
returns typed failures and does not directly project raw child frames,
prompts, tool input/output, stderr, or environment fields; forwarded final text
may repeat sensitive content.

### Smoke, policy, documentation, and deletion

- mcp_smoke.py uses the fake ACP peer to verify the two tool names, exact
  JSON-RPC 2.0 initialize/session/new/session/prompt/session/update fixtures,
  protocol-version and core/extension response-ID validation, the fixed
  event/final-message projection, one fresh session per call,
  reverse-permission cancellation, the exactly-three sandbox probe
  checkpoints, and safe artifact paths. Its
  successful peer deliberately keeps stdin/stdout open and spawns a
  descendant after the prompt response; ordinary-budget smoke asserts the
  process group, descendant, and pipes are gone, the stderr reader thread is
  joined, stdout is read synchronously, and no watcher threads are created. It
  also covers cancellation/disconnect/timeout cleanup.
- check_plugin_policy.py parses source and exact tokenized argv. It rejects
  tool filters, capability-disabling flags, turn caps, and the removed
  command/report path while accepting --always-approve. It must not depend on
  agent-controlled prose.
- README.md documents ACP-only operation, approval metadata, sandbox checks,
  deadlines, private artifacts, installation, and the three acceptance gates.
- The contract, runner, server, and documentation tests assert the review
  root schema (canonical Git top level, deterministic tracked probe,
  non-Git/empty/no-file rejection), exact before/after status-byte comparison,
  empty review `changed_files`, and the ACP projection fixtures. Gate 2
  root/status tests repeat the exact-cap and cap+1 inventory/status cases and
  require `OUTPUT_OVERFLOW`, a reaped Git child, discarded partial bytes, and
  no partial public result.
- Keep .mcp.json's exact command, cwd, tools, approval modes, startup timeout
  30, and tool timeout 300. Update only the plugin version/cachebuster needed
  for reinstall.
- Delete the old argv builder, prompt/report parser, report constants, and
  fake_grok.py in this same commit. No second selector or alternate
  result path may remain.

### Gate 2 verification

Run from the repository root:

~~~text
cd plugins/grokbuild-subagent
python3 -m unittest -v tests.test_acp tests.test_sandbox_pid tests.test_contracts tests.test_runner tests.test_server
python3 -m unittest -v tests.test_docs tests.test_plugin_metadata
python3 scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json
python3 scripts/mcp_smoke.py
python3 ../../.github/scripts/validate_plugin.py .
git diff --check
~~~

Expected result: every focused test exits 0 with OK, policy prints PASS, smoke
completes with safe artifacts, and diff-check has no output. The focused tests
must have no orphan process or thread in the ordinary-budget cases. Then search
source for removed command/report symbols, placeholders, or a second transport
and search for the retained ACP command, environment markers, session/prompt,
and session/cancel. The removed-symbol search must be empty. Commit the complete
atomic cutover only after both searches and all tests pass.

## Gate 3 — packaging portability and optional native acceptance

Gate 3 changes no product code. Its required portability/public-readiness input is the revision-bound Task 6 evidence report at `$HOME/Library/Application Support/grokbuild-subagent/runs/public-readiness-$EVIDENCE_SHA.md` from [`docs/superpowers/plans/2026-07-12-public-release-readiness.md`](2026-07-12-public-release-readiness.md), whose [Task 6 Step 5](2026-07-12-public-release-readiness.md#task-6-run-focused-readiness-verification-and-record-private-evidence) is the authoritative fresh-clone and conditional temporary `HOME`/`CODEX_HOME` source/cache identity proof. Bind `$EVIDENCE_SHA` to the current `git rev-parse --verify HEAD^{commit}`: the filename and embedded `evidence_sha` must match that HEAD, the report must contain `status: READY`, and its mode must be `0600`; otherwise Gate 3 is not ready. Gate 3 itself runs only the focused offline checks below against the current checkout; it does not repeat or claim to perform that proof. Do not run live Grok by default.

```text
cd plugins/grokbuild-subagent
python3 -m unittest -v tests.test_docs tests.test_plugin_metadata tests.test_launcher tests.test_runner
python3 scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json
python3 scripts/mcp_smoke.py
python3 ../../.github/scripts/validate_plugin.py .
git diff --check
test -z "$(git status --porcelain=v1 --untracked-files=all)"
```

Gate 3 passes only when the bound evidence report is accepted and every
focused command above succeeds, including an empty index/worktree porcelain
status for the current `$EVIDENCE_SHA`. If `tests.test_runner` reports
`sandbox_apply: Operation not permitted` under a restricted nested sandbox and
that is the isolated failing check, classify the result as environmental
`BLOCKED`; an unrestricted macOS host or CI is authoritative. Any concurrent or
other completed focused-check failure remains `FAIL`.

The earlier ACP Gate 3 live review/task exercise remains ACP-cutover evidence, not a public-readiness gate. The independent implementation reviewer must use the exact `RUNTIME_SEMANTIC_CHANGE`, `PORTABILITY_ONLY`, `SEMANTIC_CATEGORIES`, and `NATIVE_DECISION` fields; only `RUNTIME_SEMANTIC_CHANGE: YES`, `PORTABILITY_ONLY: NO`, a non-`NONE` category, written rationale, and bounded scope may produce `NATIVE_DECISION: ALLOWED`. A portability-only diff produces `NATIVE_DECISION: NOT_RUN`; missing or contradictory fields produce `NATIVE_DECISION: BLOCKED`.

## Cross-document self-review

Before each documentation or implementation handoff, compare the exact eight-document set (`AGENTS.md`, `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `LICENSE`, active ACP design, active ACP plan, and plugin README) plus the approved public-readiness design and retained ACP contracts. Then run:

~~~text
git diff --check
git status --short --branch
~~~

Reject stale active paths, contradictory approvals, unobserved host claims, placeholders, and a second transport. The active ACP plan must contain no `/Users/`, `/home/andrew`, or `/Applications/ChatGPT.app` after these replacements; the approved `/opt/homebrew/bin/python3` candidate remains valid documentation.
