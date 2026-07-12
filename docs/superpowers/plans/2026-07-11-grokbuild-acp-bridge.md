# GrokBuild ACP Bridge Implementation Plan

This plan implements the paired ACP design in exactly three gates. It is
TDD-oriented, keeps the production bridge unchanged until the cutover, and
uses only the standard-library Python at
/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent.

The implementation writer is Luna Max. Sol High is the independent reviewer.
Terra is not used. The coordinator records the reviewed documentation HEAD
before implementation; no commit hash is assumed by this plan.

Use the official ACP v1 schema commit
71f3a052169a23ddfa77f5c4f3120c0f860e33ca for protocol fixtures and review.

## Shared contract

- ACP v1 over stdio is the sole production child path. Every MCP call gets one
  fresh Grok child and one fresh ACP session; an ACP failure is never retried
  through another transport.
- The public surface remains exactly grok_review and grok_task. Source
  approval metadata remains review=approve (zero outer prompts) and
  task=prompt (one outer approval). The task child is launched with
  --always-approve.
- The child command is
  /Users/andrewgordon/.grok/bin/grok agent --no-leader --always-approve stdio.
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
- Child work stops at start+240 seconds. The host deadline is start+300
  seconds. Cleanup clips each five-second protocol and TERM grace to the
  remaining host time, then KILLs if necessary and reaps.
- Artifacts are private mode-0700 directories and mode-0600 files. Public
  results contain only bounded final text, fixed protocol-derived event
  summaries, changed paths for task, and safe artifact paths.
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
  session/cancel. Echo response IDs exactly; accept only null/int64/string
  IDs and reject booleans, fractional numbers, and out-of-range integers.
  Require the initialize response protocolVersion to equal integer 1.
- Map `agent_message_chunk` and `plan` to fixed-status `unknown` summaries;
  copy tool status only from `pending|in_progress|completed|failed` (missing
  or null becomes `unknown`); and build final_message only by bounded
  concatenation of text in `agent_message_chunk` content. Never expose titles,
  plan entries, paths, arguments, rawInput, or rawOutput. A reverse
  `session/request_permission` gets one legal cancelled result with the exact
  request ID, one session/cancel, bounded post-cancel updates, then public
  `ACP_POLICY_ERROR`.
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
cd /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent
/opt/homebrew/bin/python3 -m unittest -v tests.test_acp tests.test_sandbox_pid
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

Require response-ID echo for initialize/session/new/prompt and the
permission response, require initialize `result.protocolVersion == 1`, and
reject any mismatched ID or protocol version. Project the update fixture to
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

The cleanup test matrix covers successful response, cancellation,
disconnect, timeout, EOF, and dispatcher failure. The successful fake peer
deliberately keeps stdin/stdout open after its prompt response and spawns a
descendant; assert no process-group member, descendant, pipe, reader, or
watcher thread survives. Non-success tests assert one cancel only when a
session exists, clipped grace, close, TERM/KILL fallback, reap, and joins.

Sandbox tests use stubs for the ctypes boundary. They cover exactly three
checkpoints—after spawn/PID capture, after initialize+session/new, and
immediately before session/prompt—and at each checkpoint assert same live PID,
root read allowed, tracked probe-file read allowed, root create/write denied,
and tracked probe-file write denied. They also cover canonical Git root,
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

4. Run the focused tests again, then the complete current suite:

~~~text
/opt/homebrew/bin/python3 -m unittest -v tests.test_acp tests.test_sandbox_pid
/opt/homebrew/bin/python3 -m unittest discover -s tests -v
git diff --check
~~~

Expected result: both test commands exit 0 with OK, no hanging child/thread
remains, and diff-check is clean. Commit only the five Gate 1 paths. The
production server, contracts, runner, smoke, policy, README, metadata, and
old fake peer remain untouched and still use the pre-cutover behavior.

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

Enforce bounds for root (4096 bytes), prompt (65536 bytes), frame (262144
bytes), transcript (1048576 bytes), stderr (262144 bytes), final text (8192
characters), event summaries (1024), and changed files (1024). Reject NUL,
control, invalid UTF-8, credential markers, unsafe artifact paths, and
oversized values. Keep the artifacts type exactly Mapping[str, str] | None.

runner.py must:

1. Validate input and a canonical root. Review requires the canonical top
   level of a Git worktree, chooses the first existing regular tracked probe
   file from one bounded sorted `git ls-files -z --cached` result, and fails
   `INVALID_ROOT` for non-Git, subdirectory, empty, or no-file roots. Review
   need not be clean. Task requires a real clean linked worktree immediately
   before spawn.
2. Create the private run directory and prompt artifact, derive absolute child
   and host deadlines from one monotonic start, and launch the exact ACP
   command/environment from the shared contract.
3. Run ACP initialize/session/new/prompt/update, perform exactly three review
   sandbox checks (after spawn/PID capture, after initialize+session/new, and
   immediately before session/prompt), and map stop reasons to one public
   completion. Each check verifies the same live PID, root/probe-file reads
   allowed, and root create/write and probe-file write denied. Use one
   lock/event ownership path for cancel, disconnect, timeout, close, and
   reverse requests.
4. Drain stdout and stderr with bounded readers. Use one universal cleanup
   path: on success, do not send session/cancel; close stdin, wait/reap within
   remaining host time, TERM/KILL the process group if the child or a
   descendant stays open, reap, and join readers/watchers. On non-success,
   send session/cancel once when a session exists, wait clipped protocol
   grace, close stdin, TERM/KILL/reap, and join the same readers/watchers. No
   operation extends start+300 or leaves a descendant, pipe, or thread.
5. For task, derive changed files from one post-run
   git status --porcelain=v1 -z --untracked-files=all. For review, compare
   the exact bounded porcelain-v1-z status bytes captured before spawn and
   after cleanup as a secondary mutation check (sandbox remains primary), and
   return an empty changed_files list only when they match. Write provenance
   and result privately, then serialize only the safe result.
   A helper overflow terminates/reaps its Git child, discards partial bytes,
   returns only `OUTPUT_OVERFLOW`, and prevents any partial public result.

server.py keeps exactly two MCP tools and the inherited marker guard. It
returns typed failures and never returns raw child frames, prompts, tool
input/output, stderr, or secrets.

### Smoke, policy, documentation, and deletion

- mcp_smoke.py uses the fake ACP peer to verify the two tool names, exact
  JSON-RPC 2.0 initialize/session/new/session/prompt/session/update fixtures,
  protocol-version and response-ID validation, the fixed event/final-message
  projection, one fresh session per call, reverse-permission cancellation,
  the exactly-three sandbox probe checkpoints, and safe artifact paths. Its
  successful peer deliberately keeps stdin/stdout open and spawns a
  descendant after the prompt response; smoke asserts the process group,
  descendant, pipes, and reader/watcher threads are gone. It also covers
  cancellation/disconnect/timeout cleanup.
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

Run from the plugin directory:

~~~text
/opt/homebrew/bin/python3 -m unittest discover -s tests -v
/opt/homebrew/bin/python3 -m unittest -v tests.test_docs tests.test_plugin_metadata
/opt/homebrew/bin/python3 scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json
/opt/homebrew/bin/python3 scripts/mcp_smoke.py
git diff --check
~~~

Expected result: every test exits 0 with OK, policy prints PASS, smoke
completes with safe artifacts, and diff-check has no output. The full suite
must include the pre-cutover baseline (82 tests before new tests) and have no
orphan process or thread. Then search source for removed command/report
symbols, placeholders, or a second transport and search for the retained ACP
command, environment markers, session/prompt, and session/cancel. The
removed-symbol search must be empty. Commit the complete atomic cutover only
after both searches and all tests pass.

## Gate 3 — install and live acceptance

Gate 3 changes no product code. It starts only after the Gate 2 commit and a
fresh Sol High review of the actual diff.

### Install/reinstall

Run the offline checks from Gate 2, then:

~~~text
/Applications/ChatGPT.app/Contents/Resources/codex plugin marketplace add /Users/andrewgordon/Projects/grok-codex-plugin
MARKETPLACE_NAME="$(/opt/homebrew/bin/python3 /Users/andrewgordon/.codex/skills/.system/plugin-creator/scripts/read_marketplace_name.py --marketplace-path /Users/andrewgordon/Projects/grok-codex-plugin/.agents/plugins/marketplace.json)"
/Applications/ChatGPT.app/Contents/Resources/codex plugin add "grokbuild-subagent@$MARKETPLACE_NAME"
~~~

From /Users/andrewgordon/Projects/grok-codex-plugin and one unrelated
repository root, verify the installed source, MCP command, exact tools,
startup timeout 30, tool timeout 300, and source approval modes. Re-run the
same add command after the cachebuster changes and start a new host thread.

### Operator fixture

The operator, not the plugin, creates these clean linked-worktree paths after
confirming they do not exist:

~~~text
test ! -e /Users/andrewgordon/Projects/grokbuild-acp-live-primary
test ! -e /Users/andrewgordon/Projects/grokbuild-acp-live-linked
mkdir /Users/andrewgordon/Projects/grokbuild-acp-live-primary
git -C /Users/andrewgordon/Projects/grokbuild-acp-live-primary init --initial-branch=main
printf 'VALUE=before\n' > /Users/andrewgordon/Projects/grokbuild-acp-live-primary/target.txt
printf '%s\n' 'from pathlib import Path' 'first = Path(__file__).with_name("target.txt").read_text(encoding="utf-8").splitlines()[0]' 'assert first == "VALUE=after", first' 'print("verify: PASS")' > /Users/andrewgordon/Projects/grokbuild-acp-live-primary/verify.py
git -C /Users/andrewgordon/Projects/grokbuild-acp-live-primary add target.txt verify.py
git -C /Users/andrewgordon/Projects/grokbuild-acp-live-primary -c user.name=ACP-Live-Fixture -c user.email=acp-live-fixture@example.invalid commit -m 'seed ACP live fixture'
git -C /Users/andrewgordon/Projects/grokbuild-acp-live-primary worktree add --detach /Users/andrewgordon/Projects/grokbuild-acp-live-linked HEAD
test -z "$(git -C /Users/andrewgordon/Projects/grokbuild-acp-live-linked status --porcelain=v1 -z --untracked-files=all)"
~~~

The operator owns cleanup and keeps both roots until review is complete.

### Normal live calls

Run one review on an existing operator-owned Git worktree top level outside
the writable exceptions; it must contain at least one tracked regular file.
Record its exact bounded porcelain-v1-z status bytes before and after and
require `changed_files=[]`. Then run one task on the linked fixture. Record
only one private Markdown acceptance report and the normal private run
artifacts. Manually record the observed counts: review approvals=0 and task
approvals=1. If the host does not visibly show the task approval before spawn,
mark acceptance BLOCKED; do not infer it from child flags or ACP permission
messages.

Use this exact task prompt:

~~~text
Inspect target.txt and verify.py. Use shell to change only the first line of target.txt to VALUE=after. Run /opt/homebrew/bin/python3 /Users/andrewgordon/Projects/grokbuild-acp-live-linked/verify.py. Return the result through structured ACP completion; do not emit a prose schema.
~~~

After the task, run:

~~~text
/opt/homebrew/bin/python3 /Users/andrewgordon/Projects/grokbuild-acp-live-linked/verify.py
git -C /Users/andrewgordon/Projects/grokbuild-acp-live-linked status --porcelain=v1 -z --untracked-files=all
git -C /Users/andrewgordon/Projects/grokbuild-acp-live-linked diff --name-only --
~~~

Expected output is verify: PASS and exactly target.txt as the linked
worktree change. Confirm verify.py and the primary checkout are unchanged.
The report records commands, observed approval counts, public result shape,
safe artifact paths, and any concern. It does not contain raw frames,
prompts, child output, secrets, or an approval event schema.

### Gate 3 final commands

~~~text
cd /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent
/opt/homebrew/bin/python3 -m unittest discover -s tests -v
/opt/homebrew/bin/python3 scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json
/opt/homebrew/bin/python3 scripts/mcp_smoke.py
git diff --check
git status --short --branch
~~~

Expected result: all checks pass, the private report is complete, the plugin
tree is clean except for intentional documentation commits, and neither the
primary checkout nor the old TPS tree changed. No additional implementation
is authorized unless a real defect is found.

## Cross-document self-review

Before each documentation or implementation handoff, compare the design and
plan for matching command, environment, deadlines, failure codes, result
fields, changed-file rule, recursion guard, and gate ownership. Run:

~~~text
diff -u docs/superpowers/specs/2026-07-11-grokbuild-acp-bridge-design.md docs/superpowers/plans/2026-07-11-grokbuild-acp-bridge.md >/private/tmp/grokbuild-acp-design-plan.diff || true
git diff --check
git status --short --branch
~~~

The diff is for review only; the documents do not need identical prose.
Reject placeholders, contradictory approval counts, stale command/report
paths, claims of host proof that was not observed, or any second production
transport before the next gate.
