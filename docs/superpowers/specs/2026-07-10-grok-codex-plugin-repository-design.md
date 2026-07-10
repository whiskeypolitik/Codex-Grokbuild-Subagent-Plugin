# Grok Codex Plugin Repository Design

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

Use prompt files, `shell=False`, bounded stdout/stderr, one practical wall
timeout constant, cancellation and client-disconnect handling, process-group
termination and reaping, private run artifacts, typed failures, and no raw
secrets in results or logs. If the child emits Grok's known fail-open sandbox
warning, reject that invocation with a typed process failure; this is a small
stderr check, not a monitoring subsystem.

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

## Scope and verification

The public MCP surface contains exactly `grok_review` and `grok_task`. Tests
cover metadata and marketplace agreement, MCP initialize/list/call behavior,
input validation, sandbox selection, linked-worktree validation, argv absence
of every superseded restriction and turn cap, prompt files, report parsing,
bounded/malformed output, missing or non-executable Grok, non-zero exit,
timeout, cancellation, disconnect, process-group reaping, fail-open warning
rejection, private artifact permissions, secret-safe results, and the
cachebuster/update flow. Offline tests use a fake Grok child and do not invoke
the real binary.

After those checks pass, live acceptance uses the actual installed plugin: a
disposable `grok_review` repository and a disposable clean linked-worktree
`grok_task` repository. The task smoke must demonstrate inspection, editing,
shell use, a real test or verification command, the five-header report, and
the single Codex approval. No separate approval-probe plugin is created.

## Git boundaries and success criteria

All commits are local on `main`; no remote, push, PR, or publication is
authorized. Do not modify `/Users/andrewgordon/Documents/Local AI TPS
Optimization` or create implementation files under `/Users/andrewgordon/plugins`.
The dedicated repository must be clean after the final commit, with the
marketplace/install state and live smoke evidence reviewed by a fresh Terra
reviewer. The historical plan remains read-only input; the repo-local plan
under `docs/superpowers/plans/` is authoritative.
