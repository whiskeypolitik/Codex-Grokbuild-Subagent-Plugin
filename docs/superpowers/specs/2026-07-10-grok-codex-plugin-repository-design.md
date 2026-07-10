# Grok Codex Plugin Repository Design

## Purpose

Create a dedicated local Git repository for the personal GrokBuild Codex plugin. The repository must contain the plugin source, tests, installation metadata, and authoritative implementation plan without coupling the implementation to the Local AI TPS Optimization repository.

## Decision

Use a self-contained local marketplace repository at:

`/Users/andrewgordon/Projects/grok-codex-plugin`

The repository name is `grok-codex-plugin`. The plugin and MCP server identity remains `grokbuild-subagent` so the reviewed two-tool contract does not change.

This layout follows the Codex plugin-creator repo-marketplace convention:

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

The marketplace entry uses source path `./plugins/grokbuild-subagent`. The initial marketplace name is `personal`, which is currently unclaimed and is the plugin-creator default.

## Why This Layout

The repository is both the source checkout and an installable local Codex marketplace. Installing it once makes `grokbuild-subagent` available to new Codex tasks rooted in any repository.

Rejected alternatives:

- An external personal-marketplace entry would split source and installation metadata across unrelated directories.
- A symlink from `~/.agents/plugins` would add a fragile filesystem dependency and complicate sharing or moving the repository.
- Making the plugin the repository root would not match the required `./plugins/<plugin-name>` marketplace layout.

## Installation Flow

After implementation and validation:

1. Add the dedicated repository as a local marketplace:

   ```bash
   /Applications/ChatGPT.app/Contents/Resources/codex plugin marketplace add \
     /Users/andrewgordon/Projects/grok-codex-plugin
   ```

2. Read the marketplace name from the repo-owned metadata:

   ```bash
   /opt/homebrew/bin/python3 \
     /Users/andrewgordon/.codex/skills/.system/plugin-creator/scripts/read_marketplace_name.py \
     --marketplace-path /Users/andrewgordon/Projects/grok-codex-plugin/.agents/plugins/marketplace.json
   ```

3. Install `grokbuild-subagent@<printed-marketplace-name>`.
4. Start a new Codex task so the MCP tools are loaded.

Updates use the plugin-creator cachebuster helper against the plugin directory, followed by reinstall from the same repo marketplace and a new Codex task.

## Plan Migration

The reviewed implementation plan in the Local AI TPS Optimization repository is an input, not the implementation destination.

After this design is approved:

- Copy the plan into this repository under `docs/superpowers/plans/`.
- Make the repo-local copy authoritative.
- Replace the old plugin root `/Users/andrewgordon/plugins/grokbuild-subagent` with `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent`.
- Replace the old validation interpreter with `/Users/andrewgordon/Projects/grok-codex-plugin/.venv/bin/python3`.
- Replace personal-marketplace operations with this repo marketplace's explicit add/read/install flow.
- Preserve all reviewed runtime, approval, sandbox, timeout, report, cancellation, and acceptance contracts.
- Leave the old untracked plan and the existing Local AI TPS `AGENTS.md` untouched.

No implementation exists at the old plugin path, so no source migration, deletion, or symlink is required.

## Git Boundaries

- Initialize the dedicated repository on `main`.
- Keep commits local; do not create a remote or push.
- Commit only files inside `/Users/andrewgordon/Projects/grok-codex-plugin`.
- Use task-sized commits during implementation.
- Do not stage or modify files in the Local AI TPS Optimization repository.

## Runtime Design

Repository relocation does not change the reviewed product design:

- Exactly two Codex MCP tools: `grok_review` and `grok_task`.
- One fresh Grok 0.2.93 process per invocation.
- Review uses the built-in `read-only` sandbox.
- Task uses the built-in `workspace` sandbox and requires a clean linked Git worktree.
- Production remains dependency-free Python with fixed tool allowlists, bounded output and time, typed errors, private artifacts, cancellation, and process-group reaping.
- ACP translation remains out of scope for personal v1.

## Repository Instructions

The new root `AGENTS.md` will contain only rules relevant to this plugin: personal-v1 scope, exact Python/Grok paths, test commands, approval and sandbox boundaries, dirty-state preservation, and local-only Git behavior. It will not copy unrelated TPS optimization rules.

## Verification

Before installation:

- A repo-local ignored `.venv` supplies the development-only PyYAML dependency required by the plugin validator; the plugin runtime remains dependency-free.
- Plugin validation passes with `/Users/andrewgordon/Projects/grok-codex-plugin/.venv/bin/python3`.
- All offline unit tests and MCP smoke tests pass without invoking Grok.
- Marketplace JSON and plugin metadata agree on the plugin name and source path.
- The production timeout, approval policy, and observable MCP fields match the reviewed fixtures.

Live acceptance then proves:

- The plugin is visible from two unrelated Codex repository roots.
- `grok_review` causes no Codex write approval.
- `grok_task` causes exactly one Codex approval before Grok receives `--always-approve`.
- The bounded sandbox sentinel, cancellation, timeout, output, report, session, and linked-worktree checks pass.

## Success Criteria

- The dedicated repository contains all source, tests, marketplace metadata, instructions, and authoritative planning documents.
- The plugin can be installed from the dedicated repository and used from all Codex repositories in new tasks.
- No implementation file is created under `/Users/andrewgordon/plugins` or the Local AI TPS Optimization repository.
- No remote repository is created or pushed.
- The final dedicated-repository worktree is clean after local commits.
