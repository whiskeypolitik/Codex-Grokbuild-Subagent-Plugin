# GrokBuild Subagent

GrokBuild Subagent is a trusted personal Codex plugin. It delegates bounded
review or implementation work to the local GrokBuild CLI while keeping the
Codex-facing result typed and secret-safe. The bridge provides complete Grok
access through Grok's normal complete tool surface; it does not add an
allowlist, deny list, capability
disabler, or turn cap.

The public MCP surface is exactly two tools:

- `grok_review`: read-only investigation in Grok's built-in `read-only`
  sandbox. The source `.mcp.json` sets `approval_mode: "approve"`, so a review
  has zero Codex approval prompts.
- `grok_task`: bounded implementation in Grok's built-in `workspace` sandbox.
  The source `.mcp.json` sets `approval_mode: "prompt"`, so there is exactly
  one Codex approval before the child starts. After that approval the bridge
  adds task-only `--always-approve` to the Grok command.

The source `.mcp.json` also declares `default_tools_approval_mode: "prompt"`.
There are zero review approvals and exactly one Codex approval before
`--always-approve` for a task. The source approval fields above are checked
from `.mcp.json`. The command `codex mcp get --json` does not expose approval modes.
Its saved output is only evidence
for observable transport fields and approval correctness comes from the source
inspection plus live prompt/event counts.

## Runtime contract

The companion server uses `/opt/homebrew/bin/python3 -m bridge.server` from
the fixed plugin cwd:

```text
/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent
```

The source `.mcp.json` has `startup_timeout_sec: 30` and
`tool_timeout_sec: 300`. The runner uses these fixed lifecycle constants:

```text
DEFAULT_WALL_TIMEOUT_SEC = 240
CLEANUP_RESERVE_SEC = 60
TERMINATION_GRACE_SEC = 5
240 + 60 = 300
```

The child deadline is 240 seconds. The fixed 60-second cleanup reserve covers
TERM-to-KILL escalation, process-group reaping, bounded artifact writes, and
result serialization before the 300-second MCP host deadline. Tests use a
deterministic scaled fake-child proof and assert termination, reaping, and
artifact/result completion before the scaled host deadline.

The fixed executable is:

```text
/Users/andrewgordon/.grok/bin/grok
```

Before launch the bridge checks that it is executable and records its observed
non-empty version. Every run also records the canonical selected root, prompt
file path, complete argv, and version in private provenance.

For a canonical root and prompt file, the complete ordered argv is:

```text
review = [
  "/Users/andrewgordon/.grok/bin/grok",
  "--cwd", "<canonical-root>",
  "--prompt-file", "<absolute-prompt-file>",
  "--output-format", "plain",
  "--sandbox", "read-only",
]

task = [
  "/Users/andrewgordon/.grok/bin/grok",
  "--cwd", "<canonical-root>",
  "--prompt-file", "<absolute-prompt-file>",
  "--output-format", "plain",
  "--sandbox", "workspace",
  "--always-approve",
]
```

The bridge launches with `shell=False`, `stdin=DEVNULL`, the canonical root as
`cwd`, and a new process group. It never passes `--tools`,
`--disallowed-tools`, `--deny`, a web/MCP/memory/subagent disabler, or an
internal turn cap.

The exact sandbox/output flags are `--sandbox read-only`, `--sandbox workspace`,
and `--output-format plain`.

The user task appears first in the prompt, followed by exactly one mode
instruction and this terminal report contract:

```text
STATUS: DONE | DONE_WITH_CONCERNS | BLOCKED
FILES_CHANGED:
TESTS_RUN:
RESULT:
CONCERNS:
```

Only these five headers and the three statuses are parsed. Child stdout and
stderr remain private and bounded. The exact fail-open warning
`Sandbox could not be applied, continuing without sandbox` maps to
`GROK_SANDBOX_ERROR`.

Review accepts an existing canonical directory. Task additionally requires a
canonical, clean, linked Git worktree and repeats that validation immediately
before launch. The bridge never creates, resets, cleans, deletes, stashes, or
promotes worktrees.

Private run artifacts live below:

```text
$HOME/Library/Application Support/grokbuild-subagent/runs
```

Run directories use mode `0700`; files use mode `0600`. Results disclose only
safe artifact paths and the parsed report. Raw child output, prompts, secrets,
and environment values are not returned. Timeouts, cancellation, client
disconnect, and process-group reaping return typed failures such as
`GROK_TIMEOUT` and `GROK_CANCELLED`.

Normal Grok session files may remain under Grok's own state. The bridge does
not manage persistent sessions.

## Offline checks

Run these commands from the plugin directory. They use offline fake-child tests
and never invoke live Grok:

```bash
/opt/homebrew/bin/python3 -m unittest -v tests.test_docs
/opt/homebrew/bin/python3 -m unittest discover -s /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests -v
/opt/homebrew/bin/python3 /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/scripts/mcp_smoke.py
/opt/homebrew/bin/python3 /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json
/Users/andrewgordon/Projects/grok-codex-plugin/.venv/bin/python3 /Users/andrewgordon/.codex/skills/.system/plugin-creator/scripts/validate_plugin.py /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent
```

The policy checker accepts exactly one `codex mcp get --json` path and checks
only fields that transport output emits: serialized server name
`grokbuild_subagent`, enabled/disabled state, stdio command/args/env/env_vars/cwd,
`startup_timeout_sec: 30.0`, `tool_timeout_sec: 300.0`, the exact two enabled
tools, and a present `disabled_tools: null`. It does not infer source approval
settings.

## Install from the repository marketplace

After offline tests and validation pass, the repository marketplace is an
explicit non-default marketplace, so add its repository root once:

```bash
/Applications/ChatGPT.app/Contents/Resources/codex plugin marketplace add /Users/andrewgordon/Projects/grok-codex-plugin
MARKETPLACE_NAME="$(/opt/homebrew/bin/python3 /Users/andrewgordon/.codex/skills/.system/plugin-creator/scripts/read_marketplace_name.py --marketplace-path /Users/andrewgordon/Projects/grok-codex-plugin/.agents/plugins/marketplace.json)"
/Applications/ChatGPT.app/Contents/Resources/codex plugin add "grokbuild-subagent@$MARKETPLACE_NAME"
```

The default personal marketplace at `~/.agents/plugins/marketplace.json` is
implicit; do not run `codex plugin marketplace add` for that default path.
The generic reinstall form is `codex plugin add <plugin>@<marketplace>`; for
this plugin it is `codex plugin add grokbuild-subagent@<marketplace>`.
Verify plugin visibility from two unrelated repository roots before live use.

## Updating and cachebusters

Use the plugin-creator helper instead of hand-editing external
`marketplace.json` or `config.toml`:

```bash
/opt/homebrew/bin/python3 /Users/andrewgordon/.codex/skills/.system/plugin-creator/scripts/update_plugin_cachebuster.py /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent
MARKETPLACE_NAME="$(/opt/homebrew/bin/python3 /Users/andrewgordon/.codex/skills/.system/plugin-creator/scripts/read_marketplace_name.py --marketplace-path /Users/andrewgordon/Projects/grok-codex-plugin/.agents/plugins/marketplace.json)"
/Applications/ChatGPT.app/Contents/Resources/codex plugin add "grokbuild-subagent@$MARKETPLACE_NAME"
```

Preserve the existing version prefix. `update_plugin_cachebuster.py` replaces
exactly one `+codex.` suffix; it never appends another suffix. For example,
`0.1.0+codex.old` becomes
`0.1.0+codex.new`; it does not append another suffix or increment the base
version. Reinstall from the same marketplace, then start a new thread so Codex
loads the updated MCP server and tools.

## Live smoke order

Live acceptance is deliberately after the offline gate:

1. Confirm the policy checker, full offline discovery, MCP smoke, and plugin
   validator pass without a model call.
2. From two unrelated repository roots, confirm the installed plugin is
   visible.
3. Run a `grok_review` smoke in a disposable repository. Observe zero Codex
   approval prompts, built-in `read-only`, a parsed five-header report, safe
   artifact paths, and no mutation.
4. Run a `grok_task` smoke in a clean disposable linked worktree. Observe
   exactly one approval before the child starts, built-in `workspace`,
   task-only `--always-approve`, one changed worktree, an unchanged primary
   checkout, and independent test/command verification.

Do not manufacture live cancellation, disconnect, timeout, reaping, or
fail-open triggers; the deterministic fake-child tests cover those paths.

## V1 exclusions

V1 does not implement ACP translation, hooks, apps, external services,
publication infrastructure, automatic worktree management, custom sandboxing,
fake HOME/GROK_HOME state, generalized policy engines, approval-probe plugins,
or bridge-managed persistent sessions.
