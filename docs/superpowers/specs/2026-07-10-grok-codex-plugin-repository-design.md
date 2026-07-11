# Grok Codex Plugin Repository Design

> **Historical / superseded (2026-07-11):** This document records the removed plain-output, five-header bridge. It is retained unchanged for historical context. The authoritative ACP replacement is [2026-07-11-grokbuild-acp-bridge-design.md](2026-07-11-grokbuild-acp-bridge-design.md), with execution details in [2026-07-11-grokbuild-acp-bridge.md](../plans/2026-07-11-grokbuild-acp-bridge.md).

## Purpose

Create a small, capable personal Codex plugin that lets a coordinator delegate
review or implementation work to the local GrokBuild CLI. The source checkout
is also a local Codex marketplace, so one installation makes the plugin
available to new Codex tasks rooted in any repository.

## Repository and marketplace

Use the dedicated repository:

`/Users/andrewgordon/Projects/grok-codex-plugin`

The repository name is `grok-codex-plugin`. The plugin, MCP server, and tool
namespace are `grokbuild-subagent`.

```text
/Users/andrewgordon/Projects/grok-codex-plugin/
├── .agents/plugins/marketplace.json
├── plugins/grokbuild-subagent/
│   ├── .codex-plugin/plugin.json
│   ├── .mcp.json
│   ├── bridge/
│   ├── scripts/
│   ├── tests/
│   └── README.md
├── docs/superpowers/plans/
├── docs/superpowers/specs/
├── AGENTS.md
└── .gitignore
```

The marketplace is named `personal` and contains the local source path
`./plugins/grokbuild-subagent`. Its repository-local location is
`/Users/andrewgordon/Projects/grok-codex-plugin/.agents/plugins/marketplace.json`.
The plugin-creator manifest is authoritative for plugin metadata; the
companion `.mcp.json` declares one stdio server.

## Installation and update flow

After implementation, review, offline tests, MCP smoke, and plugin validation
pass, add the repository as a local marketplace:

```text
/Applications/ChatGPT.app/Contents/Resources/codex plugin marketplace add \
  /Users/andrewgordon/Projects/grok-codex-plugin
```

Read the marketplace name from the repository-owned JSON with the
plugin-creator helper, set `MARKETPLACE_NAME` to its output, install
`grokbuild-subagent@$MARKETPLACE_NAME`, and start fresh Codex tasks. Verify
visibility from two unrelated repository roots. For later source updates, use
the plugin-creator cachebuster helper, reinstall from the same marketplace,
and use a new task so the updated MCP server is loaded.

## Codex MCP approval configuration

The plugin's `.mcp.json` uses the current Codex MCP server configuration shape;
approval is declared in the server object, not in `plugin.json` or in an
invented plugin field:

```json
{
  "mcpServers": {
    "grokbuild-subagent": {
      "command": "/opt/homebrew/bin/python3",
      "args": ["-m", "bridge.server"],
      "cwd": "/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent",
      "enabled_tools": ["grok_review", "grok_task"],
      "default_tools_approval_mode": "prompt",
      "tools": {
        "grok_review": {"approval_mode": "approve"},
        "grok_task": {"approval_mode": "prompt"}
      },
      "startup_timeout_sec": 30,
      "tool_timeout_sec": 300
    }
  }
}
```

The installed `/Applications/ChatGPT.app/Contents/Resources/codex` reports
`codex-cli 0.144.0-alpha.4`. A read-only `codex -c` schema probe accepts the
shape above and `mcp get --json` reports the two enabled tools and the `30.0`
and `300.0` second timeouts. An invalid approval value is rejected and names
the supported enum `auto | prompt | writes | approve`. `mcp get --json` does
not echo approval modes, so the offline metadata test must inspect the exact
`.mcp.json` shape and live acceptance evidence must count approval requests:
zero for `grok_review`, exactly one for `grok_task`, with the task child
starting only after that approval. The bridge, not Codex metadata, adds
`--always-approve` to the task-mode Grok argv after the approved MCP call.

The installed `/Users/andrewgordon/.grok/bin/grok --help` reports the
top-level options `--cwd`, `--prompt-file`, `--output-format` (values
`plain | json | streaming-json`), `--sandbox`, and `--always-approve`; `--version`
reports `grok 0.2.93`. The bridge uses the top-level invocation form below;
the separate `grok agent` command is a transport interface and is not part of
this child contract.

## Corrected runtime policy

This is a trusted personal tool. The coordinator chooses `grok_review` for
read-only investigation and `grok_task` when implementation authority is
appropriate.

- `grok_review` launches Grok with its normal complete tool surface and the
  built-in `read-only` sandbox.
- `grok_task` launches Grok with its normal complete tool surface and the
  built-in `workspace` sandbox. It requires one Codex approval; only after
  that approval does the bridge pass `--always-approve`.
- Neither mode passes `--tools`, `--disallowed-tools`, or `--deny`; neither
  mode disables web access, MCP, memory, or Grok subagents; neither mode
  imposes `--max-turns` or another internal-turn cap.
- The old hardcoded tool allow/deny matrix, disabled web/MCP/memory/subagent
  behavior, review Edit/Write bans, Bash denial, and `--max-turns 4` (or any
  equivalent turn cap) are explicitly superseded and must not be migrated
  into runtime code, tests, prompts, or acceptance claims.
- V1 does not implement ACP translation. It does not add custom sandboxing,
  fake HOME/GROK_HOME state, sandbox sentinels or event-correlation systems,
  approval-probe plugins, generalized policy engines, persistent sessions,
  automatic worktree management, hooks, apps, external services, publication
  infrastructure, or cross-platform abstraction.

## Bridge boundary

Production is dependency-free Python launched with `/opt/homebrew/bin/python3`.
Development-only validator dependencies may live in an ignored repository-local
`.venv`; the bridge itself imports only the standard library. The fixed Grok
executable is `/Users/andrewgordon/.grok/bin/grok`. Before a run, verify that
it exists, is executable, and can report a non-empty version. Record the
observed version in private provenance without rejecting a compatible future
version solely because it is not an old exact pin.

Use prompt files, `shell=False`, bounded stdout/stderr, one practical child
wall-timeout constant, cancellation and client-disconnect handling,
process-group termination and reaping, private run artifacts, typed failures,
and no raw secrets in results or logs. The MCP host deadline remains
`MCP_TOOL_TIMEOUT_SEC = 300`, matching `.mcp.json` `tool_timeout_sec`. The
runner's primary child limit is `DEFAULT_WALL_TIMEOUT_SEC = 240`; reserve a
fixed `CLEANUP_RESERVE_SEC = 60` after that deadline for process-group
termination, a `TERMINATION_GRACE_SEC = 5` TERM-to-KILL grace, reaping, bounded
artifact writes, and result serialization. Keep this as a fixed strict margin,
not a timeout-calculation framework: `240 + 60 = 300`, and every timeout,
cancellation, or disconnect path must complete cleanup and return before the
MCP host deadline. Deterministic fake-child tests use scaled copies of these
constants to prove the child is reaped and the typed result/artifacts are
returned before the host deadline. Define the exact stderr substring
`GROK_FAIL_OPEN_WARNING = "Sandbox could not be applied, continuing without sandbox"`,
observed in the installed `/Users/andrewgordon/.grok/bin/grok` binary's string
table. If captured stderr contains this substring, reject that invocation as
`GROK_SANDBOX_ERROR`. This is a small stderr check, not a
monitoring, sentinel, or event-correlation subsystem.

Review accepts a canonical existing directory. Task additionally accepts only
a canonical, clean, linked Git worktree selected by the coordinator. The
bridge validates the worktree and repeats the validation immediately before
launch; it never creates, cleans, resets, deletes, stashes, or promotes
worktrees.

Artifacts live below:

`$HOME/Library/Application Support/grokbuild-subagent/runs`

Use private directory/file permissions. Keep the prompt, bounded stdout and
stderr, parsed result, and basic provenance private. Return only safe artifact
paths plus the parsed five-header report. The report headers are:

```text
STATUS: DONE | DONE_WITH_CONCERNS | BLOCKED
FILES_CHANGED:
TESTS_RUN:
RESULT:
CONCERNS:
```

Validate the five required headers, output bounds, and basic consistency; do
not build a large grammar or provenance framework.

For every child, construct the complete deterministic argv in this order:

```text
common = [
  "/Users/andrewgordon/.grok/bin/grok",
  "--cwd", str(canonical_root),
  "--prompt-file", str(prompt_path),
  "--output-format", "plain",
]
review = common + ["--sandbox", "read-only"]
task = common + ["--sandbox", "workspace", "--always-approve"]
```

`canonical_root` and `prompt_path` are absolute paths. Do not add
`--tools`, `--disallowed-tools`, `--deny`, any web/MCP/memory/subagent
disabler, `--max-turns`, or another turn cap. Launch this exact argv with
`shell=False`, `stdin=DEVNULL`, `cwd=str(canonical_root)`, and
`start_new_session=True` so the process group can be terminated and reaped.
Persist the selected canonical root, prompt path, complete argv, and observed
version in private provenance; return only safe artifact paths and parsed
report data.

`build_prompt(mode, user_prompt)` keeps the user task first, then adds exactly
one mode instruction: `Execution mode: review. Use the built-in read-only
sandbox. Do not modify the repository.` for review, or `Execution mode: task.
Use the built-in workspace sandbox. Make only the requested changes in the
selected linked worktree.` for task. It then requires a terminal report with
these exact ordered headers, each appearing once:

```text
STATUS: DONE | DONE_WITH_CONCERNS | BLOCKED
FILES_CHANGED:
TESTS_RUN:
RESULT:
CONCERNS:
```

Prompt-content tests must assert the user task, exact mode instruction, exact
header order, and the three allowed statuses. Report
parsing recognizes only those five headers and statuses.

Use these named bounds and failure codes rather than an open-ended contract:

- `MAX_ROOT_BYTES = 4096`, `MAX_PROMPT_BYTES = 65536`,
  `MAX_STDOUT_BYTES = 262144`, `MAX_STDERR_BYTES = 262144`,
  `MAX_REPORT_BYTES = 65536`, and `MAX_REPORT_FIELD_CHARS = 8192`.
- The complete typed failure set is `INVALID_INPUT`, `INVALID_ROOT`,
  `INVALID_WORKTREE`, `ARTIFACT_ERROR`, `GROK_EXEC_ERROR`, `GROK_TIMEOUT`,
  `GROK_CANCELLED`, `GROK_SANDBOX_ERROR`, `GROK_EXIT_ERROR`, and
  `GROK_REPORT_ERROR`. Input/root/worktree failures happen before a child;
  artifact failures cover private run creation or permissions;
  `GROK_EXEC_ERROR` covers binary/version/spawn failure; timeout covers
  elapsed-time termination; cancellation covers only the runner/server
  cancellation-token or client-disconnect lifecycle termination, and report
  parsing never recognizes a cancellation marker or emits `GROK_CANCELLED`.
  `GROK_SANDBOX_ERROR` covers stderr containing the exact
  `GROK_FAIL_OPEN_WARNING` substring; exit error covers a
  non-zero child status; and report error covers invalid, malformed, or
  over-bound output. No other bridge failure codes are exposed.
- A successful child report (`DONE`, `DONE_WITH_CONCERNS`, or `BLOCKED`) has
  `outcome: "ok"`, `code: null`, a parsed report, and safe artifact paths. A
  failure has `outcome: "error"`, one of the codes above, and no report;
  pre-run failures have `artifacts: null`, while post-run failures may expose
  only safe artifact paths. These combinations are enforced by tests.

## Scope and verification

The public MCP surface contains exactly `grok_review` and `grok_task`. Tests
cover metadata and marketplace agreement, MCP initialize/list/call behavior,
input validation, sandbox selection, linked-worktree validation, the complete
argv (including canonical root, prompt file, plain output, sandbox, and
task-only approval), absence of every superseded restriction and turn cap,
prompt contents, report parsing, bounded/malformed output, missing or
non-executable Grok, non-zero exit, timeout, cancellation, disconnect,
process-group reaping, cleanup before the host deadline, fail-open warning
rejection, private artifact permissions, secret-safe results, and the
cachebuster/update flow. Offline tests use a fake Grok child and do not invoke
the real binary. The fake timeout test scales the 240/60/300 values down,
records process-group termination and `poll()` reaping, and asserts that
artifacts and the typed result are returned before the scaled host deadline.

After those checks pass, live acceptance uses the actual installed plugin: a
disposable `grok_review` repository and a disposable clean linked-worktree
`grok_task` repository. The review smoke must observe zero Codex approval
requests. The task smoke must demonstrate inspection, editing, shell use, a
real test or verification command, the five-header report, exactly one Codex
approval before the child starts, and `--always-approve` in the task argv. No
separate approval-probe plugin is created. Cancellation, disconnect, process
reaping, output-limit, and fail-open-warning behavior remain deterministic
fake-child offline/MCP tests. The cancellation fake child sleeps until the
runner/server lifecycle path terminates and reaps it, producing
`GROK_CANCELLED`; the timeout fake child exceeds the scaled child deadline and
proves cleanup/result return before the scaled host deadline; the fail-open
fake child emits the exact `GROK_FAIL_OPEN_WARNING` substring and produces
`GROK_SANDBOX_ERROR`. Live acceptance does not manufacture fault triggers or
sentinel infrastructure.

## Git boundaries and success criteria

All commits are local on `main`; no remote, push, PR, or publication is
authorized. Do not modify `/Users/andrewgordon/Documents/Local AI TPS
Optimization` or create implementation files under `/Users/andrewgordon/plugins`.
The dedicated repository must be clean after the final commit, with the
marketplace/install state and live smoke evidence reviewed by a fresh Terra
reviewer. The historical plan remains read-only input; the repo-local plan
under `docs/superpowers/plans/` is authoritative.
