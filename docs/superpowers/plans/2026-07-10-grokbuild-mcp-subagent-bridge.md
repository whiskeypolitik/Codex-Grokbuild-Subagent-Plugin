# GrokBuild MCP Subagent Bridge Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and locally install a small personal Codex plugin exposing exactly `grok_review` and `grok_task`, backed by the local GrokBuild CLI and usable from Codex tasks rooted in any repository.

**Architecture:** A dependency-free Python stdio MCP server validates the two tool contracts, creates private run artifacts, validates the selected root, launches one fresh Grok process with the built-in review or task sandbox, and returns a bounded parsed report or typed failure. Review is read-only at the Grok sandbox boundary; task requires a clean linked worktree and one Codex approval before the bridge passes `--always-approve`.

**Tech Stack:** `/opt/homebrew/bin/python3`, standard-library Python, JSON-RPC over stdio, Git, Grok at `/Users/andrewgordon/.grok/bin/grok`, Codex plugin-creator metadata, and `unittest`.

## Global Constraints

- Repository: `/Users/andrewgordon/Projects/grok-codex-plugin` on local `main`; no remote, push, PR, or publication.
- Plugin root: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent`.
- Marketplace: `/Users/andrewgordon/Projects/grok-codex-plugin/.agents/plugins/marketplace.json`, name `personal`, source `./plugins/grokbuild-subagent`.
- Production bridge uses `/opt/homebrew/bin/python3` and only the Python standard library. An ignored `/Users/andrewgordon/Projects/grok-codex-plugin/.venv` may hold validator development dependencies.
- The plugin manifest declares one MCP companion and no skills, hooks, or apps. The MCP server exposes exactly `grok_review` and `grok_task`.
- `grok_review` uses the normal complete Grok tool surface with `--sandbox read-only`. `grok_task` uses the normal complete tool surface with `--sandbox workspace`; `--always-approve` is passed only after the single Codex approval for that tool call.
- Do not pass `--tools`, `--disallowed-tools`, or `--deny`; do not disable web, MCP, memory, or Grok subagents; do not impose `--max-turns` or any internal-turn cap. The old allow/deny matrix, disabled capabilities, review Edit/Write bans, Bash denial, and four-turn limit are superseded and must not appear as runtime requirements, tests, prompts, or acceptance claims.
- Fixed executable: `/Users/andrewgordon/.grok/bin/grok`. Verify existence, executability, and a non-empty version response; record the observed version in private provenance and accept compatible future versions rather than enforcing an old exact pin.
- Use prompt files, `shell=False`, bounded stdout/stderr, one practical wall-timeout constant (`DEFAULT_WALL_TIMEOUT_SEC = 300`), cancellation and client-disconnect handling, process-group termination and reaping, and typed failures. Reject the known Grok fail-open sandbox warning found in captured stderr.
- Review roots must be canonical existing directories. Task roots must additionally be canonical, existing, clean linked Git worktrees. The bridge never creates, deletes, resets, cleans, stashes, or promotes worktrees.
- Store private artifacts below `$HOME/Library/Application Support/grokbuild-subagent/runs` with private directory/file modes. Keep prompt, stdout, stderr, result, and provenance private; return only safe artifact paths and parsed report fields, never raw output or secrets.
- The five report headers are `STATUS`, `FILES_CHANGED`, `TESTS_RUN`, `RESULT`, and `CONCERNS`; valid statuses are `DONE`, `DONE_WITH_CONCERNS`, and `BLOCKED`. Validate header order, bounded output, and basic consistency without building a large grammar.
- Do not add ACP translation, custom sandboxing, fake HOME/GROK_HOME, approval-probe plugins, sentinel/event-correlation infrastructure, generalized policy engines, persistent bridge-managed sessions, automatic worktree management, hooks/apps, external services, publication infrastructure, or cross-platform abstraction.
- Never modify `/Users/andrewgordon/Documents/Local AI TPS Optimization` or create implementation files under `/Users/andrewgordon/plugins/grokbuild-subagent`.
- Unless a command gives another cwd, run plugin tests and scripts from `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent`.

## Task 1: Create plugin metadata, marketplace entry, and repository rules

**Files:**

- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/.agents/plugins/marketplace.json`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/.codex-plugin/plugin.json`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/.mcp.json`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/bridge/__init__.py`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/test_plugin_metadata.py`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/AGENTS.md`
- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/.gitignore`

**Interfaces:** The manifest name, marketplace entry name, MCP server name, and namespace are `grokbuild-subagent`. `.mcp.json` launches `/opt/homebrew/bin/python3 -m bridge.server` with cwd `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent` and declares only the two public tools. Use the plugin-creator-supported approval declaration so review is non-approving and task prompts for one approval; do not invent unsupported manifest fields. The resulting server entry must expose the equivalent of `enabled_tools: ["grok_review", "grok_task"]`, a prompting default, review approval `approve`, and task approval `prompt`, plus explicit startup/tool timeouts supported by the installed Codex schema.

- [ ] **Step 1: Write the failing metadata test.** Load both JSON files and assert the exact names, relative marketplace source, top-level marketplace `name: "personal"`, plugin policy values `AVAILABLE`/`ON_INSTALL` and category, manifest `mcpServers: "./.mcp.json"`, required interface metadata/default prompt, production interpreter/cwd, and exactly two enabled tool names. Assert no skills/hooks/apps declaration and no source-level restriction flags or turn cap.
- [ ] **Step 2: Run the focused test and observe the expected failure.**

  Run from `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent`:

  ```text
  /opt/homebrew/bin/python3 -m unittest -v tests.test_plugin_metadata
  ```

  Expected: FAIL because the plugin metadata files do not yet exist.
- [ ] **Step 3: Scaffold and fill the minimal metadata.** From `/Users/andrewgordon/.codex/skills/.system/plugin-creator`, run `/opt/homebrew/bin/python3 scripts/create_basic_plugin.py grokbuild-subagent --path /Users/andrewgordon/Projects/grok-codex-plugin/plugins --marketplace-path /Users/andrewgordon/Projects/grok-codex-plugin/.agents/plugins/marketplace.json --with-mcp --with-marketplace`. Set valid semver, real author/description/interface values, `mcpServers`, the two tool names, and the supported per-tool approval settings. Add only plugin-relevant root rules and ignore `.venv`, Python caches, and private run artifacts. Create the development-only validator environment with `/opt/homebrew/bin/python3 -m venv /Users/andrewgordon/Projects/grok-codex-plugin/.venv` and install its validator dependency with `/Users/andrewgordon/Projects/grok-codex-plugin/.venv/bin/python3 -m pip install PyYAML`; do not import that dependency from production bridge code.
- [ ] **Step 4: Run focused tests and validator.**

  ```text
  /opt/homebrew/bin/python3 -m unittest -v tests.test_plugin_metadata
  /Users/andrewgordon/Projects/grok-codex-plugin/.venv/bin/python3 /Users/andrewgordon/.codex/skills/.system/plugin-creator/scripts/validate_plugin.py /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent
  ```

  Expected: focused tests and validator exit 0; production files remain dependency-free.
- [ ] **Step 5: Commit and report.** Commit only these metadata/rules files with a task-sized message and report the commit hash, exact files, tests, and clean status.

## Task 2: Implement contracts, prompt construction, and report parsing

**Files:**

- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/bridge/contracts.py`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/test_contracts.py`

**Interfaces:** Define `ToolInput`, `Report`, `BridgeFailure`, `parse_tool_input(value)`, `result_payload(outcome, code, report, artifacts)`, `build_prompt(mode, user_prompt)`, and `parse_report(raw: bytes)`. The input object is exactly `{root: string, prompt: string}` with non-empty bounded strings, no extra keys, absolute canonical root requirement deferred to the runner, and no actual NUL bytes. The result object always has `outcome`, `code`, `report`, and `artifacts`; pre-run failures use null report/artifacts, post-run failures disclose only safe artifact paths.

- [ ] **Step 1: Write failing contract tests.** Cover missing/extra keys, wrong types, empty/over-limit values, actual NUL bytes, invalid mode, and contradictory result combinations. Assert the ten typed error codes and null-artifact invariants.
- [ ] **Step 2: Run `tests.test_contracts` and observe the expected missing-module/API failure.**
- [ ] **Step 3: Write failing report tests.** Cover all three valid statuses, exact five-header order, empty fields, duplicate/reordered/header-like lines, leading/trailing narrative, BOM, CRLF, missing final LF, invalid UTF-8, NUL, oversized output, and cancellation markers. Assert malformed output is `GROK_REPORT_ERROR` and cancellation maps to `GROK_CANCELLED`.
- [ ] **Step 4: Implement the smallest dataclasses, JSON-safe payload builder, prompt-file text, and bounded five-header parser.** Do not parse stderr or return raw output.
- [ ] **Step 5: Run the focused suite and broader existing tests.**

  ```text
  /opt/homebrew/bin/python3 -m unittest -v tests.test_contracts
  ```

  Expected: all contract and parser tests pass with no Grok process.
- [ ] **Step 6: Commit and report.**

## Task 3: Implement root validation, artifacts, and the bounded Grok runner

**Files:**

- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/bridge/runner.py`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/fixtures/fake_grok.py`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/test_runner.py`

**Interfaces:** Implement `validate_review_root(raw_root) -> Path`, `validate_linked_worktree(raw_root) -> Path`, `grok_argv(mode, prompt_path, root) -> list[str]`, `create_run()`, and `execute(mode, tool_input, cancellation) -> dict[str, object]`. Use `GROK_BIN`, `DEFAULT_WALL_TIMEOUT_SEC = 300`, bounded stream constants, and a cancellation token that can register/clear the child process group.

- [ ] **Step 1: Write failing temporary-fixture tests.** Under `/private/tmp/grokbuild-subagent-tests/`, create only disposable Git fixtures needed for canonical review roots, missing/non-directory roots, primary checkout rejection, bare repository rejection, subdirectory rejection, malformed `.git` control file rejection, dirty linked-worktree rejection, and one clean detached linked-worktree acceptance. Assert `INVALID_ROOT`/`INVALID_WORKTREE` exactly and do not touch either source repository.
- [ ] **Step 2: Run the root tests and observe the expected failure.**
- [ ] **Step 3: Write failing artifact/argv tests.** Assert private run root checks, `0700` run directories, `0600` files, safe path disclosure, prompt-file creation, no raw stdout/stderr/secrets in results, review `--sandbox read-only`, task `--sandbox workspace --always-approve`, and the complete argv contains none of the superseded restriction flags or any turn-cap flag.
- [ ] **Step 4: Write failing fake-child lifecycle tests.** Cover non-executable/missing binary, non-empty version probe and future-compatible version, valid report, malformed/bounded stdout, non-zero exit, timeout, cancellation, client disconnect, process-group termination/reaping, and the exact fail-open warning rejection. The fake child must never be the real Grok binary.
- [ ] **Step 5: Implement minimal runner behavior.** Validate roots, verify the fixed binary/version, create private artifacts, write the prompt file, launch with `shell=False` and the selected built-in sandbox, cap streams, detect the warning, terminate/reap on every cancellation/timeout/disconnect path, parse only bounded stdout, and map typed failures. Repeat the task worktree validation immediately before launch.
- [ ] **Step 6: Run focused and broader runner tests.**

  ```text
  /opt/homebrew/bin/python3 -m unittest -v tests.test_runner
  ```

  Expected: all fake-child, root, artifact, argv, timeout, cancellation, output, and reaping tests pass without a real Grok invocation.
- [ ] **Step 7: Commit and report.**

## Task 4: Implement the stdio MCP server and offline smoke

**Files:**

- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/bridge/server.py`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/test_server.py`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/scripts/mcp_smoke.py`

**Interfaces:** Implement `serve_stdio(reader, writer, execute_fn=execute)` and a one-active-call request state. Support `initialize`, `notifications/initialized`, `ping`, `tools/list`, `tools/call`, negotiated cancellation notifications, `shutdown`, and `exit`; return standard JSON-RPC parse/invalid-request/method-not-found errors. Route only `grok_review` and `grok_task`, with their exact input schemas and read-only/destructive annotations.

- [ ] **Step 1: Write failing protocol tests.** Send initialize/list/call/error transcripts and assert exactly two descriptors, exact schemas, structured content matching text content, `isError` matching the typed outcome, and no resources/prompts.
- [ ] **Step 2: Write failing lifecycle tests.** Inject a sleeping fake runner, send cancellation and stdin EOF, and assert one response, typed cancellation, no surviving child, and clean shutdown/exit. Assert a second concurrent call receives one active-call error and does not start another child.
- [ ] **Step 3: Run the focused server tests and observe the expected failure.**
- [ ] **Step 4: Implement the minimal reader/worker/writer coordination.** Keep prompts, raw child output, environment values, and secrets off stdout/stderr diagnostics; wait for process-group reaping before a cancellation/disconnect response or server exit.
- [ ] **Step 5: Implement `scripts/mcp_smoke.py`.** Start the exact `.mcp.json` command for offline handshake/list/invalid-call checks and use an injected fake runner for cancellation/timeout/disconnect. It must never launch `/Users/andrewgordon/.grok/bin/grok`.
- [ ] **Step 6: Run focused tests and smoke.**

  ```text
  /opt/homebrew/bin/python3 -m unittest -v tests.test_server
  /opt/homebrew/bin/python3 /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/scripts/mcp_smoke.py
  ```

  Expected: protocol output is JSON-RPC only, exactly two tools are listed, and no fake child survives.
- [ ] **Step 7: Commit and report.**

## Task 5: Add policy checks, README, and update/cachebuster documentation

**Files:**

- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/scripts/check_plugin_policy.py`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/README.md`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/fixtures/codex-mcp-get.json`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/test_docs.py`

- [ ] **Step 1: Write failing documentation/policy tests.** Assert the README documents trusted personal scope, complete Grok access, built-in sandbox names, one task approval, fixed executable/version provenance, timeout/cancellation/reaping, private artifacts, fail-open warning rejection, secret-safe results, exact two tools, offline fake-child tests, install from the repository marketplace, cachebuster/reinstall/new-task flow, two-root visibility, live smoke order, and explicit v1 exclusions. Assert the fixture and checker cover only fields actually emitted by `codex mcp get --json` and do not infer approval from transport metadata.
- [ ] **Step 2: Run the focused docs test and observe the expected failure.**
- [ ] **Step 3: Implement the policy checker and README.** The checker accepts one JSON path, validates command/cwd/tool names/timeout/observable disabled-tools state, and rejects missing or contradictory fields. README commands use the exact repository paths and `/Users/andrewgordon/Projects/grok-codex-plugin/.venv/bin/python3` only for the validator. Document that normal Grok session files may remain under Grok's own state; the bridge does not manage persistent sessions.
- [ ] **Step 4: Run docs, full offline, smoke, and validator checks.**

  ```text
  /opt/homebrew/bin/python3 -m unittest -v tests.test_docs
  /opt/homebrew/bin/python3 -m unittest discover -s /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests -v
  /opt/homebrew/bin/python3 /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/scripts/mcp_smoke.py
  /Users/andrewgordon/Projects/grok-codex-plugin/.venv/bin/python3 /Users/andrewgordon/.codex/skills/.system/plugin-creator/scripts/validate_plugin.py /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent
  ```

  Expected: all tests, smoke, and validator exit 0; no real Grok invocation occurs.
- [ ] **Step 5: Commit and report.**

## Task 6: Offline integration gate, installation, and live acceptance

**Evidence root:** Use a private disposable root such as `/private/tmp/grokbuild-subagent-acceptance/`; it is not plugin source and is not committed. Do not create an approval-probe plugin. Any user authentication or Codex approval prompt is an external interaction for the coordinator to surface.

- [ ] **Step 1: Run the complete pre-install gate.** Proceed only after the corrected plan is READY and every implementation task has an accepted Terra Ultra review. From `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent`, run `/opt/homebrew/bin/python3 -m unittest discover -s tests -v`, `/opt/homebrew/bin/python3 scripts/mcp_smoke.py`, `/opt/homebrew/bin/python3 scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json`, and `/Users/andrewgordon/Projects/grok-codex-plugin/.venv/bin/python3 /Users/andrewgordon/.codex/skills/.system/plugin-creator/scripts/validate_plugin.py /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent`. Confirm all pass before installation.
- [ ] **Step 2: Install the repository marketplace.** Run:

  ```text
  /Applications/ChatGPT.app/Contents/Resources/codex plugin marketplace add /Users/andrewgordon/Projects/grok-codex-plugin
  MARKETPLACE_NAME="$(/opt/homebrew/bin/python3 /Users/andrewgordon/.codex/skills/.system/plugin-creator/scripts/read_marketplace_name.py --marketplace-path /Users/andrewgordon/Projects/grok-codex-plugin/.agents/plugins/marketplace.json)"
  /Applications/ChatGPT.app/Contents/Resources/codex plugin add "grokbuild-subagent@$MARKETPLACE_NAME"
  ```

  Start fresh tasks after installation; do not reuse a task that predates the install or cachebuster.
- [ ] **Step 3: Verify visibility from two unrelated repository roots.** From two disposable repositories, run the Codex plugin listing/MCP inspection commands and record that `grokbuild-subagent` is visible from both. Keep repository setup limited to disposable local fixtures.
- [ ] **Step 4: Run the real review smoke.** In a disposable repository, call `grok_review` with a prompt that asks Grok to inspect a known file and return the five-header report. Require built-in `read-only`, no write approval, a successful parsed report, safe artifact paths, and no repository mutation.
- [ ] **Step 5: Run the real task smoke after one Codex approval.** In a clean disposable linked worktree, call `grok_task` with a prompt that requires Grok to inspect a file, edit one file, invoke shell, run a real test or verification command, and return the five-header report. Require one Codex approval, built-in `workspace`, `--always-approve` only after that approval, a changed worktree, an unchanged primary checkout, and an independently verified test/command result. Record the exact shell/test command Grok reports.
- [ ] **Step 6: Exercise cancellation/disconnect live boundaries only through the actual plugin smoke.** Confirm typed timeout/cancellation behavior, child termination/reaping, fail-open warning rejection, and private artifacts; do not add a second plugin or sentinel/event framework.
- [ ] **Step 7: Run a fresh Terra Ultra review of the complete repository and evidence.** Terra must inspect all commits, offline tests, MCP smoke, validator, marketplace/install state, both live smokes, final Git status, and remote absence, and return READY only with zero Critical or Important findings. If Terra reports findings, dispatch a fresh Luna Max remediation worker with exact findings, require a local commit, rerun the affected tests, and obtain a fresh Terra Ultra review before proceeding.
- [ ] **Step 8: Final clean-state check.** Confirm the dedicated repository is clean on `main`, no remote exists, no changes occurred in `/Users/andrewgordon/Documents/Local AI TPS Optimization`, and all required evidence paths/results are recorded for the final handoff.

## Coordinator review gates

After every implementation task, the coordinator waits for the worker's
commit/report, dispatches a fresh Terra Ultra review of the real diff and fresh
test output, and does not dispatch the next writer until Terra returns READY
with zero Critical or Important findings and the repository is clean. Findings
require a fresh Luna Max remediation worker followed by a fresh Terra Ultra review. The
final completion claim requires all offline/live gates, a final Terra READY,
clean Git status, no remote, and untouched historical repository state.
