# GrokBuild Subagent

GrokBuild Subagent is a dependency-free trusted local bridge. Its public MCP
surface is exactly `grok_review` and `grok_task`. Both calls create one fresh
Grok child and one ACP v1 session; an ACP failure is typed and never retried
through another transport.

## Runtime contract

Production uses `/opt/homebrew/bin/python3` and the standard library only. The
child command is exactly:

```text
/Users/andrewgordon/.grok/bin/grok agent --no-leader --always-approve stdio
```

The command runs with `shell=False`, the canonical Git worktree as `cwd`,
stdin/stdout/stderr pipes, and a new process group. The prompt travels over
ACP. Grok keeps its complete normal capability surface; the bridge adds no
tool filters, capability disablers, hooks, or internal turn cap.

`grok_review` has source approval mode `approve` (zero outer approvals) and
sets `GROK_SANDBOX=read-only`. `grok_task` has source approval mode `prompt`
(one outer approval), removes any inherited `GROK_SANDBOX`, and keeps the
child's `--always-approve` behavior. Both child environments set
`GROKBUILD_SUBAGENT_CHILD=1`; the parent environment is unchanged.

Review requires the canonical top level of an existing Git worktree. One
bounded `git ls-files -z --cached` inventory selects the first existing regular
tracked probe file by raw path bytes. Exactly three checks bind the same child
PID: after spawn, after `session/new`, and immediately before `session/prompt`.
Each check verifies root and probe reads are allowed and root/probe writes are
denied. Review compares bounded porcelain status bytes before spawn and after
cleanup. Task requires a clean linked worktree immediately before spawn and
derives changed paths from one bounded post-run status.

The child deadline is 240 seconds and the host deadline is 300 seconds. One
cleanup path closes stdin, sends at most one ACP cancel on failures, terminates
the process group with TERM/KILL as needed, reaps descendants, and joins all
readers before the original host deadline.

## Safe results and artifacts

Results contain only a bounded `ACPCompletion`: stop reason, sanitized final
message, fixed event summaries, and safe task changed paths. Tool titles,
arguments, locations, raw input/output, prompts, session IDs, environment
values, child frames, stderr, and secrets never cross MCP.

Private artifacts remain under:

```text
$HOME/Library/Application Support/grokbuild-subagent/runs
```

Run directories are mode `0700`; `prompt.txt`, `transcript.ndjson`,
`stderr.txt`, `provenance.json`, and `result.json` are mode `0600`. The
inherited child marker blocks recursive bridge startup with `ACP_POLICY_ERROR`
and exit 78 before stdin is read.

## Offline Gate 2 checks

Run from this plugin directory:

```bash
/opt/homebrew/bin/python3 -m unittest discover -s tests -v
/opt/homebrew/bin/python3 -m unittest -v tests.test_docs tests.test_plugin_metadata
/opt/homebrew/bin/python3 scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json
/opt/homebrew/bin/python3 scripts/mcp_smoke.py
git diff --check
```

The fake ACP peer keeps both pipes open after a successful response and spawns
a descendant. Smoke and unit tests assert that the process group, descendant,
pipes, and reader/watcher threads are gone. No live Grok call is made by these
checks.

## Installation and acceptance gates

Install the repository marketplace and plugin with the host's normal plugin
commands, then start a new host thread after a cachebuster update:

```bash
/Applications/ChatGPT.app/Contents/Resources/codex plugin marketplace add /Users/andrewgordon/Projects/grok-codex-plugin
/opt/homebrew/bin/python3 /Users/andrewgordon/.codex/skills/.system/plugin-creator/scripts/update_plugin_cachebuster.py /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent
MARKETPLACE_NAME="$(/opt/homebrew/bin/python3 /Users/andrewgordon/.codex/skills/.system/plugin-creator/scripts/read_marketplace_name.py --marketplace-path /Users/andrewgordon/Projects/grok-codex-plugin/.agents/plugins/marketplace.json)"
/Applications/ChatGPT.app/Contents/Resources/codex plugin add "grokbuild-subagent@$MARKETPLACE_NAME"
```

Gate 1 is
the isolated ACP client and sandbox probe. Gate 2 is this single atomic
production cutover. Gate 3 reinstalls the plugin and performs operator-owned
live review/task acceptance in a clean linked-worktree fixture. Gate 3 records
review approvals `0` and task approvals `1`; if the task approval is not
visible, acceptance is `BLOCKED` rather than inferred.
