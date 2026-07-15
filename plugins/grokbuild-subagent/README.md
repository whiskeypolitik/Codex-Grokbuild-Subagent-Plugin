# GrokBuild Subagent

GrokBuild Subagent is a dependency-free trusted local bridge. Its public MCP
surface is exactly `grok_review` and `grok_task`. Each accepted run that reaches
launch starts one fresh Grok child and attempts one fresh ACP v1 session; an ACP
failure is typed and never retried through another transport. Pre-run
validation, cancellation, or artifact setup failures may launch neither.

## Safe results and artifacts

Each MCP result has an outer `outcome` (`ok` or `error`) and typed `code`
(`null` on success, a failure code on error). `result` is a nullable
`ACPCompletion`: on success it contains the stop reason, validated final message
forwarded from `agent_message_chunk` text, fixed-label event summaries, and safe task
changed paths; on error it is `null`. `artifacts` is a nullable mapping whose
values are safe absolute paths to the private run artifacts when a run
directory exists. ACP child tool titles, arguments, locations, raw input/output,
prompts, session IDs, child frames, and stderr are not directly projected
through MCP. Inherited environment fields are also not directly projected, but
forwarded final text may repeat sensitive prompt, repository, or environment
content. Public text rejects controls and a short credential-marker list;
this is not comprehensive redaction.

Private artifacts remain under:

```text
$HOME/Library/Application Support/grokbuild-subagent/runs
```

Run directories are mode `0700`; `prompt.txt`, `transcript.ndjson`,
`stderr.txt`, `provenance.json`, and `result.json` are mode `0600`. Any nonempty
`GROKBUILD_SUBAGENT_CHILD` value blocks recursive bridge startup with
`ACP_POLICY_ERROR` and exit 78 before stdin is read; an unset or empty value does
not trigger the guard.

## Installation

From a clone, set `REPO_ROOT` to the clone root and register the local `grokbuild` marketplace with `codex plugin marketplace add "$REPO_ROOT"`; install `grokbuild-subagent` by following the root [README](../../README.md). Start a new Codex task after installation or a cachebuster update.

## Update

From a clean clone, run the root README update procedure: fetch and fast-forward `origin/main`, reinstall with `codex plugin add`, and start a new task. End users do not run `update_plugin_cachebuster.py` or commit a tracked manifest change; an upstream packaging change supplies any new cachebuster. Keep the marketplace name `grokbuild` and plugin name `grokbuild-subagent` unchanged.

## Runtime contract

Codex invokes `./scripts/launch_server.sh` with `cwd: .` and no Python arguments. The launcher accepts only an absolute `GROKBUILD_PYTHON`, then checks `/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, `/usr/bin/python3`, and `PATH` `python3`; every candidate must be executable and report Python 3.10 or newer. It preserves cwd/environment and executes `python -m bridge.server`.

`runner.py` resolves Grok only as `Path.home() / ".grok/bin/grok"` and launches `agent --no-leader --always-approve stdio` over ACP. It never searches `PATH` for Grok and accepts no Grok override. Review has zero outer approval prompts, keeps Grok's built-in `GROK_SANDBOX=read-only`, and wraps the child in a fixed macOS Seatbelt profile that denies `file-write*` for the canonical review root, its absolute Git directory, and its absolute Git common directory. The outer profile is additive and uses `allow default`; the bridge adds no tool filters, capability-disabling flags, or internal turn cap. Task has exactly one outer approval, retains the workspace sandbox, and removes inherited `GROK_SANDBOX`; after approval the child has Grok's complete normal capabilities and runs with `--always-approve`. Both modes set `GROKBUILD_SUBAGENT_CHILD=1`. Review runs exactly three ordered live-PID sandbox checkpoints: after initialize and before `session/new`, after `session/new`, and immediately before `session/prompt`. Each checkpoint requires the same live child PID, canonical-root and tracked-probe reads allowed, and canonical-root create/write plus tracked-probe write denied. `session/request_permission` is accepted only while a prompt is in flight and only with a nonempty `sessionId` equal to the established active session; pre-session, null-session, mismatched-session, and out-of-scope requests fail closed with `ACP_PROTOCOL_ERROR`. ACP child work has a deadline of 240 seconds, and the ACP child-lifecycle cleanup budget ends 300 seconds after the run starts. Every success and non-success outcome enters one bounded cleanup path: non-success sends one `session/cancel` when a session exists, then closes stdin, signals the child process group (TERM then KILL as needed) for the child and descendants, waits/reaps within the remaining budget, joins the stderr reader within that budget, then closes streams; success skips cancel and follows the same remaining steps. Receive, grace, signal, wait, and stderr-join steps do not open a second lifecycle budget; final waits and joins are clipped to the time remaining. At the exact expired-budget edge, cleanup closes streams and signals the process group but does not guarantee completed reap, thread exit, or pipe removal before return. The 300-second value is not a whole-call wall-time guarantee: post-ACP Git/status capture, result projection, and artifact writes may finish later. Review also compares exact bounded Git status bytes captured before spawn and after cleanup and returns no changed files only when they match. ACP wire JSON encodes UTF-8 directly. Prompts are limited to 32 MiB, frames to 64 MiB, and both-direction frame bytes plus stderr share one demand-grown 1 GiB lifecycle budget. There is no independent stderr, final-message, or event-summary count cap; shared-budget excess is `OUTPUT_OVERFLOW`. Other failure codes, artifact permissions, and approval modes remain unchanged.

Task requires a clean linked worktree immediately before spawn.

## Offline verification

```bash
python3 -m unittest -v tests.test_docs tests.test_plugin_metadata tests.test_launcher tests.test_runner
python3 scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json
python3 scripts/mcp_smoke.py
python3 ../../.github/scripts/validate_plugin.py .
git diff --check
```

These focused checks use the fake ACP peer and never invoke live Grok or require credentials. `tests.test_runner` includes a real macOS sandbox probe; in nested or restricted macOS sandboxes, `sandbox-exec` may fail with `sandbox_apply: Operation not permitted`. The authoritative execution environment for that check is an unrestricted macOS host/CI. The remote macOS workflow runs the complete unit suite once. Its `tests.test_docs` case invokes `mcp_smoke.py`, and the workflow invokes `mcp_smoke.py` once more as an explicit step, so smoke runs twice overall.

## Acceptance boundary

Gate 1, Gate 2, and Gate 3 remain ACP-cutover terminology. Gate 3 packaging validation is not a live acceptance gate; record `BLOCKED` when a required external host or approval observation is absent. The implementation review must use `RUNTIME_SEMANTIC_CHANGE`, `PORTABILITY_ONLY`, `SEMANTIC_CATEGORIES`, and `NATIVE_DECISION`; a portability-only diff records `RUNTIME_SEMANTIC_CHANGE: NO`, `PORTABILITY_ONLY: YES`, `SEMANTIC_CATEGORIES: NONE`, and `NATIVE_DECISION: NOT_RUN`. Only `RUNTIME_SEMANTIC_CHANGE: YES`, `PORTABILITY_ONLY: NO`, a non-`NONE` category, written rationale, and bounded scope can produce `NATIVE_DECISION: ALLOWED`; missing or ambiguous fields are `NATIVE_DECISION: BLOCKED`.
