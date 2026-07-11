# GrokBuild MCP Subagent Bridge Implementation Plan

> **Historical / superseded (2026-07-11):** This document plans the removed plain-output, five-header bridge and is retained unchanged for historical context. The authoritative ACP replacement is [2026-07-11-grokbuild-acp-bridge-design.md](../specs/2026-07-11-grokbuild-acp-bridge-design.md), with execution details in this plan's successor [2026-07-11-grokbuild-acp-bridge.md](2026-07-11-grokbuild-acp-bridge.md).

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
- `.mcp.json` uses the current Codex server fields `enabled_tools`, `default_tools_approval_mode`, `tools.<tool>.approval_mode`, `startup_timeout_sec`, and `tool_timeout_sec`: the enabled list is exactly `['grok_review', 'grok_task']`, the default is `prompt`, `grok_review` is `approve`, `grok_task` is `prompt`, startup timeout is `30`, and tool timeout is `300`. `approve` means no Codex approval for that MCP call; `prompt` means one approval request for that MCP call. These fields are server configuration, not invented `plugin.json` metadata.
- `grok_review` uses the normal complete Grok tool surface with `--sandbox read-only`. `grok_task` uses the normal complete tool surface with `--sandbox workspace`; `--always-approve` is passed only after the single Codex approval for that tool call.
- Do not pass `--tools`, `--disallowed-tools`, or `--deny`; do not disable web, MCP, memory, or Grok subagents; do not impose `--max-turns` or any internal-turn cap. The old allow/deny matrix, disabled capabilities, review Edit/Write bans, Bash denial, and four-turn limit are superseded and must not appear as runtime requirements, tests, prompts, or acceptance claims.
- Fixed executable: `/Users/andrewgordon/.grok/bin/grok`. Verify existence, executability, and a non-empty version response; record the observed version in private provenance and accept compatible future versions rather than enforcing an old exact pin.
- Use prompt files, `shell=False`, bounded stdout/stderr, one practical child wall-timeout constant (`DEFAULT_WALL_TIMEOUT_SEC = 240`), cancellation and client-disconnect handling, process-group termination and reaping, and typed failures. The MCP host deadline remains `MCP_TOOL_TIMEOUT_SEC = 300`, matching `.mcp.json` `tool_timeout_sec`; reserve a fixed `CLEANUP_RESERVE_SEC = 60` after the child deadline, including `TERMINATION_GRACE_SEC = 5` TERM-to-KILL grace, reaping, bounded artifact writes, and result serialization. Keep the strict relation `240 + 60 = 300`; do not build a dynamic timeout-calculation system. Deterministic fake-child tests must use scaled copies of these values and prove termination/reaping/artifact/result completion before the host deadline. Define `GROK_FAIL_OPEN_WARNING = "Sandbox could not be applied, continuing without sandbox"`, the exact substring observed in `/Users/andrewgordon/.grok/bin/grok`; reject any captured stderr containing it as `GROK_SANDBOX_ERROR`.
- The installed Grok 0.2.93 help contract is top-level `--cwd <CWD>`, `--prompt-file <PATH>`, `--output-format plain`, `--sandbox <PROFILE>`, and task-only `--always-approve`; do not use the separate `grok agent` transport command. `grok_argv(mode, prompt_path, root)` returns exactly:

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

  The runner passes this exact list to `Popen(..., shell=False, stdin=DEVNULL, cwd=str(canonical_root), start_new_session=True)`, persists the canonical root, prompt path, argv, and observed version in private provenance, and passes no restrictive flag, web/MCP/memory/subagent disabler, or turn cap.
- Review roots must be canonical existing directories. Task roots must additionally be canonical, existing, clean linked Git worktrees. The bridge never creates, deletes, resets, cleans, stashes, or promotes worktrees.
- Store private artifacts below `$HOME/Library/Application Support/grokbuild-subagent/runs` with private directory/file modes. Keep prompt, stdout, stderr, result, and provenance private; return only safe artifact paths and parsed report fields, never raw output or secrets.
- The five report headers are `STATUS`, `FILES_CHANGED`, `TESTS_RUN`, `RESULT`, and `CONCERNS`; valid statuses are `DONE`, `DONE_WITH_CONCERNS`, and `BLOCKED`. Validate header order, bounded output, and basic consistency without building a large grammar.
- `build_prompt(mode, user_prompt)` keeps the user task first, then adds exactly `Execution mode: review. Use the built-in read-only sandbox. Do not modify the repository.` for review or `Execution mode: task. Use the built-in workspace sandbox. Make only the requested changes in the selected linked worktree.` for task, followed by one terminal report with this exact ordered block: `STATUS: DONE | DONE_WITH_CONCERNS | BLOCKED`, `FILES_CHANGED:`, `TESTS_RUN:`, `RESULT:`, `CONCERNS:`. Prompt tests assert the user text, exact mode instruction, exact header order, and allowed statuses.
- Do not add ACP translation, custom sandboxing, fake HOME/GROK_HOME, approval-probe plugins, sentinel/event-correlation infrastructure, generalized policy engines, persistent bridge-managed sessions, automatic worktree management, hooks/apps, external services, publication infrastructure, or cross-platform abstraction.
- Never modify `/Users/andrewgordon/Documents/Local AI TPS Optimization` or create implementation files under `/Users/andrewgordon/plugins/grokbuild-subagent`.
- Unless a command gives another cwd, run plugin tests and scripts from `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent`.

## Execution controls

- Use a fresh Luna Max worker for every bounded planning, implementation,
  test, setup, documentation, or remediation task. Use a fresh Terra Ultra
  worker for every review and final verification. Never run simultaneous
  writers in the shared repository.
- Every Luna worker must use TDD (failing test, observed failure, minimal
  implementation, focused pass, broader relevant pass), make one local commit,
  and report exactly `STATUS`, `FILES_CHANGED`, `TESTS_RUN`, `RESULT`,
  `CONCERNS`, and `COMMIT`.
- Terra reviews the real diff and fresh test output. A Critical or Important
  finding requires a fresh Luna Max remediation worker with the exact finding
  and current line reference, then a fresh Terra Ultra review. The coordinator
  dispatches the next writer only after Terra returns READY with zero Critical
  or Important findings and the repository is clean.
- The Phase 1 design/plan correction follows the same gates: only design and
  plan files may change, and the correction worker commits locally before the
  Terra plan review.

## Task 1: Create plugin metadata, marketplace entry, and repository rules

**Files:**

- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/.agents/plugins/marketplace.json`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/.codex-plugin/plugin.json`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/.mcp.json`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/bridge/__init__.py`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/test_plugin_metadata.py`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/AGENTS.md`
- Modify: `/Users/andrewgordon/Projects/grok-codex-plugin/.gitignore`

**Interfaces:** The manifest name, marketplace entry name, MCP server name, and namespace are `grokbuild-subagent`. `.mcp.json` launches `/opt/homebrew/bin/python3 -m bridge.server` with cwd `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent` and declares only the two public tools. Its server object must contain exactly the current Codex MCP fields `enabled_tools: ["grok_review", "grok_task"]`, `default_tools_approval_mode: "prompt"`, `tools.grok_review.approval_mode: "approve"`, `tools.grok_task.approval_mode: "prompt"`, `startup_timeout_sec: 30`, and `tool_timeout_sec: 300`, alongside the transport fields. Do not invent approval fields in `plugin.json`; the installed Codex schema accepts these server keys. The `approve` review setting yields zero Codex approval requests; the `prompt` task setting yields exactly one MCP approval request, after which the bridge adds `--always-approve` to the Grok task argv.

- [ ] **Step 1: Write the failing metadata test.** Load the marketplace, `plugin.json`, and `.mcp.json`; assert the exact names, relative marketplace source, top-level marketplace `name: "personal"`, plugin policy values `AVAILABLE`/`ON_INSTALL` and category, manifest `mcpServers: "./.mcp.json"`, required interface metadata/default prompt, production interpreter/cwd, exactly two enabled tool names, default approval `prompt`, per-tool approvals `approve`/`prompt`, and host timeouts `30`/`300`. Assert no skills/hooks/apps declaration and no source-level restriction flags or turn cap; the runner's separate child/cleanup constants are `240`/`60` and must not be confused with the MCP `300`-second host timeout.
- [ ] **Step 2: Run the focused test and observe the expected failure.**

  Run from `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent`:

  ```text
  /opt/homebrew/bin/python3 -m unittest -v tests.test_plugin_metadata
  ```

  Expected: FAIL because the plugin metadata files do not yet exist.
- [ ] **Step 3: Scaffold and fill the minimal metadata.** From `/Users/andrewgordon/.codex/skills/.system/plugin-creator`, run `/opt/homebrew/bin/python3 scripts/create_basic_plugin.py grokbuild-subagent --path /Users/andrewgordon/Projects/grok-codex-plugin/plugins --marketplace-path /Users/andrewgordon/Projects/grok-codex-plugin/.agents/plugins/marketplace.json --with-mcp --with-marketplace`. Set valid semver, real author/description/interface values, `mcpServers`, the two tool names, the exact server approval fields and timeouts above, and no unsupported manifest fields. Add only plugin-relevant root rules and ignore `.venv`, Python caches, and private run artifacts. Create the development-only validator environment with `/opt/homebrew/bin/python3 -m venv /Users/andrewgordon/Projects/grok-codex-plugin/.venv` and install its validator dependency with `/Users/andrewgordon/Projects/grok-codex-plugin/.venv/bin/python3 -m pip install PyYAML`; do not import that dependency from production bridge code.
- [ ] **Step 4: Run focused tests and validator.**

  ```text
  /opt/homebrew/bin/python3 -m unittest -v tests.test_plugin_metadata
  /Users/andrewgordon/Projects/grok-codex-plugin/.venv/bin/python3 /Users/andrewgordon/.codex/skills/.system/plugin-creator/scripts/validate_plugin.py /Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent
  /Applications/ChatGPT.app/Contents/Resources/codex -c 'mcp_servers.grokbuild_subagent.command="/opt/homebrew/bin/python3"' -c 'mcp_servers.grokbuild_subagent.args=["-m","bridge.server"]' -c 'mcp_servers.grokbuild_subagent.cwd="/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent"' -c 'mcp_servers.grokbuild_subagent.enabled_tools=["grok_review","grok_task"]' -c 'mcp_servers.grokbuild_subagent.default_tools_approval_mode="prompt"' -c 'mcp_servers.grokbuild_subagent.tools.grok_review.approval_mode="approve"' -c 'mcp_servers.grokbuild_subagent.tools.grok_task.approval_mode="prompt"' -c 'mcp_servers.grokbuild_subagent.startup_timeout_sec=30' -c 'mcp_servers.grokbuild_subagent.tool_timeout_sec=300' mcp get grokbuild_subagent --json
  ```

  Expected: focused tests, validator, and the read-only schema probe exit 0; probe JSON reports the two enabled tools and `30.0`/`300.0` second timeouts; production files remain dependency-free. A separate probe with `approval_mode="bogus"` must fail and list `auto`, `prompt`, `writes`, and `approve`.
- [ ] **Step 5: Commit and report.** Commit only these metadata/rules files with a task-sized message and report the commit hash, exact files, tests, and clean status.

## Task 2: Implement contracts, prompt construction, and report parsing

**Files:**

- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/bridge/contracts.py`
- Create: `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent/tests/test_contracts.py`

**Interfaces:** Define `ToolInput`, `Report`, `BridgeFailure`, `parse_tool_input(value)`, `result_payload(outcome, code, report, artifacts)`, `build_prompt(mode, user_prompt)`, and `parse_report(raw: bytes)`. Use `MAX_ROOT_BYTES = 4096`, `MAX_PROMPT_BYTES = 65536`, `MAX_STDOUT_BYTES = 262144`, `MAX_STDERR_BYTES = 262144`, `MAX_REPORT_BYTES = 65536`, and `MAX_REPORT_FIELD_CHARS = 8192`. The input object is exactly `{root: string, prompt: string}` with non-empty UTF-8-bounded strings, no extra keys, absolute canonical root requirement deferred to the runner, and no actual NUL bytes. `build_prompt` must keep `user_prompt` first, add exactly `Execution mode: review. Use the built-in read-only sandbox. Do not modify the repository.` for review or `Execution mode: task. Use the built-in workspace sandbox. Make only the requested changes in the selected linked worktree.` for task, then require exactly this terminal header order: `STATUS: DONE | DONE_WITH_CONCERNS | BLOCKED`, `FILES_CHANGED:`, `TESTS_RUN:`, `RESULT:`, `CONCERNS:`. The complete failure code set is `INVALID_INPUT`, `INVALID_ROOT`, `INVALID_WORKTREE`, `ARTIFACT_ERROR`, `GROK_EXEC_ERROR`, `GROK_TIMEOUT`, `GROK_CANCELLED`, `GROK_SANDBOX_ERROR`, `GROK_EXIT_ERROR`, and `GROK_REPORT_ERROR`. The result object always has `outcome`, `code`, `report`, and `artifacts`: a valid report is `outcome: "ok"`, `code: null`, parsed report plus safe artifact paths; a failure is `outcome: "error"`, one listed code, and no report; pre-run failures have null artifacts, while post-run failures disclose only safe artifact paths.

- [ ] **Step 1: Write failing contract tests.** Cover missing/extra keys, wrong types, empty/over-limit values at the named byte bounds, actual NUL bytes, invalid mode, every listed failure mapping, and contradictory result combinations. Assert the exact ten-code taxonomy, valid-report invariants, pre-run null-artifact invariant, and post-run safe-path-only invariant.
- [ ] **Step 2: Run `tests.test_contracts` and observe the expected missing-module/API failure.**
- [ ] **Step 3: Write failing report and prompt tests.** Cover all three valid statuses, exact five-header order, empty fields, duplicate/reordered/header-like lines, leading/trailing narrative, BOM, CRLF, missing final LF, invalid UTF-8, NUL, and a report over `MAX_REPORT_BYTES` or a field over `MAX_REPORT_FIELD_CHARS`. Report parsing recognizes only the five headers and three statuses; it does not interpret cancellation markers or produce `GROK_CANCELLED`. Assert malformed or over-bound output is `GROK_REPORT_ERROR`. For every mode, assert `build_prompt` preserves the user task before the exact mode instruction (`Execution mode: review...` or `Execution mode: task...`) and emits the exact ordered five-header block once, including the allowed status line.
- [ ] **Step 4: Implement the smallest dataclasses, JSON-safe payload builder, exact prompt-file text, and bounded five-header parser.** Do not parse stderr or return raw output.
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

**Interfaces:** Implement `validate_review_root(raw_root) -> Path`, `validate_linked_worktree(raw_root) -> Path`, `grok_argv(mode, prompt_path, root) -> list[str]`, `create_run()`, and `execute(mode, tool_input, cancellation) -> dict[str, object]`. Use `GROK_BIN`, `MCP_TOOL_TIMEOUT_SEC = 300`, `DEFAULT_WALL_TIMEOUT_SEC = 240`, `CLEANUP_RESERVE_SEC = 60`, `TERMINATION_GRACE_SEC = 5`, `MAX_STDOUT_BYTES = 262144`, `MAX_STDERR_BYTES = 262144`, and a cancellation token that can register/clear the child process group. `grok_argv` must return these complete exact lists, with absolute canonical paths and this ordering:

  ```text
  review = [
      "/Users/andrewgordon/.grok/bin/grok",
      "--cwd", str(canonical_root),
      "--prompt-file", str(prompt_path),
      "--output-format", "plain",
      "--sandbox", "read-only",
  ]
  task = [
      "/Users/andrewgordon/.grok/bin/grok",
      "--cwd", str(canonical_root),
      "--prompt-file", str(prompt_path),
      "--output-format", "plain",
      "--sandbox", "workspace",
      "--always-approve",
  ]
  ```

  The runner passes that list to `Popen` with `shell=False`, `stdin=DEVNULL`, `cwd=root`, and `start_new_session=True`; it persists root, prompt path, argv, and observed version in private provenance. Map missing/non-executable/version/spawn failures to `GROK_EXEC_ERROR`, elapsed timeout to `GROK_TIMEOUT`, cancellation or client disconnect to `GROK_CANCELLED`, fail-open warning to `GROK_SANDBOX_ERROR`, non-zero exit to `GROK_EXIT_ERROR`, and invalid or over-bound report output to `GROK_REPORT_ERROR`.

- [ ] **Step 1: Write failing temporary-fixture tests.** Under `/private/tmp/grokbuild-subagent-tests/`, create only disposable Git fixtures needed for canonical review roots, missing/non-directory roots, primary checkout rejection, bare repository rejection, subdirectory rejection, malformed `.git` control file rejection, dirty linked-worktree rejection, and one clean detached linked-worktree acceptance. Assert `INVALID_ROOT`/`INVALID_WORKTREE` exactly and do not touch either source repository.
- [ ] **Step 2: Run the root tests and observe the expected failure.**
- [ ] **Step 3: Write failing artifact/argv/provenance tests.** Assert private run root checks, `0700` run directories, `0600` files, safe path disclosure, prompt-file creation, no raw stdout/stderr/secrets in results, exact review and task argv including canonical `--cwd`, `--prompt-file`, `--output-format plain`, sandbox, and task-only `--always-approve`, no superseded restriction or turn-cap flag, `shell=False`, `cwd=root`, and `start_new_session=True`. Assert private provenance records root, prompt path, complete argv, and observed version.
- [ ] **Step 4: Write failing fake-child lifecycle tests.** Cover non-executable/missing binary, non-empty version probe and future-compatible version, valid report, malformed stdout, stdout over `MAX_STDOUT_BYTES`, stderr over `MAX_STDERR_BYTES`, non-zero exit, timeout, cancellation, client disconnect, process-group termination/reaping, and fail-open warning rejection. The sleeping fake child must be terminated through the cancellation token or client-disconnect lifecycle path and the reaped result must map to `GROK_CANCELLED`; no stdout cancellation marker is used. Add a deterministic timeout-budget test with scaled values (for example child `0.25s`, cleanup reserve `0.20s`, host `0.45s`) and a fake child that sleeps beyond the child deadline: assert `GROK_TIMEOUT`, `poll() is not None`, private artifacts/result are complete, and the call returns before the scaled host deadline. Also assert the production relation `DEFAULT_WALL_TIMEOUT_SEC + CLEANUP_RESERVE_SEC == MCP_TOOL_TIMEOUT_SEC` without waiting 300 seconds. For the sandbox case, the fake child must emit the exact `GROK_FAIL_OPEN_WARNING` substring and the result must map to `GROK_SANDBOX_ERROR`. The fake child must never be the real Grok binary; each assertion must use the exact failure code mapping above.
- [ ] **Step 5: Implement minimal runner behavior.** Validate roots, verify the fixed binary/version, create private artifacts, write the exact prompt file, launch with the exact argv, `shell=False`, `cwd=root`, `start_new_session=True`, and the selected built-in sandbox, cap streams, detect `GROK_FAIL_OPEN_WARNING` in stderr, terminate/reap on every cancellation/timeout/disconnect path, and bound cleanup plus artifact/result finalization by the fixed 60-second reserve before the 300-second host deadline. Parse only bounded stdout and map typed failures. Repeat the task worktree validation immediately before launch; do not add a dynamic timeout framework or turn cap.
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
- [ ] **Step 2: Write failing lifecycle tests.** Inject a sleeping fake runner, send cancellation and stdin EOF, and assert one response, typed cancellation, no surviving child, and clean shutdown/exit before the fixed MCP host deadline. Assert a second concurrent call receives one active-call error and does not start another child.
- [ ] **Step 3: Run the focused server tests and observe the expected failure.**
- [ ] **Step 4: Implement the minimal reader/worker/writer coordination.** Keep prompts, raw child output, environment values, and secrets off stdout/stderr diagnostics; wait for process-group reaping and bounded artifact/result finalization before a cancellation/disconnect response or server exit, within the 60-second cleanup reserve.
- [ ] **Step 5: Implement `scripts/mcp_smoke.py`.** Start the exact `.mcp.json` command for offline handshake/list/invalid-call checks and use an injected fake runner for cancellation/timeout/disconnect. It must never launch `/Users/andrewgordon/.grok/bin/grok`; the injected timeout case must use scaled child/cleanup/host deadlines and assert the MCP response arrives before the scaled host deadline.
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

- [ ] **Step 1: Write failing documentation/policy tests.** Assert the README documents trusted personal scope, complete Grok access, built-in sandbox names, the exact `.mcp.json` approval fields and host `30`/`300` second timeouts, the child `DEFAULT_WALL_TIMEOUT_SEC = 240`, fixed `CLEANUP_RESERVE_SEC = 60`, `TERMINATION_GRACE_SEC = 5`, strict `240 + 60 = 300` relation, deterministic scaled fake-child proof before the host deadline, zero review approvals, exactly one task approval before `--always-approve`, the complete ordered argv and prompt-header contract, fixed executable/version/root/prompt/argv provenance, timeout/cancellation/reaping, private artifacts, fail-open warning rejection, secret-safe results, exact two tools, offline fake-child tests, install from the repository marketplace, cachebuster/reinstall/new-task flow, two-root visibility, live smoke order, and explicit v1 exclusions. Assert the fixture and checker cover only fields actually emitted by `codex mcp get --json`; the checker must not claim that `mcp get --json` exposes approval modes, and approval correctness must come from exact `.mcp.json` inspection plus live prompt/event counts.
- [ ] **Step 2: Run the focused docs test and observe the expected failure.**
- [ ] **Step 3: Implement the policy checker and README.** The checker accepts one JSON path, validates command/cwd/tool names/host timeouts/observable disabled-tools state, and rejects missing or contradictory fields. Add a separate static `.mcp.json` assertion for `default_tools_approval_mode` and the two per-tool `approval_mode` values; do not infer approval from transport metadata. Document the child/cleanup/host deadline contract, exact argv and prompt contract, provenance fields, and scaled fake-child evidence. README commands use the exact repository paths and `/Users/andrewgordon/Projects/grok-codex-plugin/.venv/bin/python3` only for the validator. Document that normal Grok session files may remain under Grok's own state; the bridge does not manage persistent sessions.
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
- [ ] **Step 4: Run the real review smoke.** In a disposable repository, call `grok_review` with a prompt that asks Grok to inspect a known file and return the five-header report. Require built-in `read-only`, zero Codex MCP approval requests, a successful parsed report, safe artifact paths, the exact review argv (canonical `--cwd`, prompt file, `--output-format plain`, `--sandbox read-only`), and no repository mutation. Record the observed approval count and private provenance showing the review child launch, selected root, prompt path, argv, and observed version.
- [ ] **Step 5: Run the real task smoke after one Codex approval.** In a clean disposable linked worktree, call `grok_task` with a prompt that requires Grok to inspect a file, edit one file, invoke shell, run a real test or verification command, and return the five-header report. Require exactly one Codex MCP approval request, then the task child launch with built-in `workspace` and `--always-approve`, no second approval request, the exact task argv ordering, a changed worktree, an unchanged primary checkout, and an independently verified test/command result. Record the approval event count/order, private provenance or equivalent safe argv evidence (including root, prompt path, argv, and version), and the exact shell/test command Grok reports.
- [ ] **Step 6: Keep fault and lifecycle evidence offline.** Do not manufacture live cancellation, disconnect, timeout, process-reaping, or fail-open-warning triggers. The fake-child runner tests and injected MCP smoke already provide deterministic evidence for those paths; live acceptance is limited to the two normal smokes above and does not add a second plugin, sentinel, or event-correlation framework.
- [ ] **Step 7: Run a fresh Terra Ultra review of the complete repository and evidence.** Terra must inspect all commits, offline tests, MCP smoke, validator, marketplace/install state, both live smokes, final Git status, and remote absence, and return READY only with zero Critical or Important findings. If Terra reports findings, dispatch a fresh Luna Max remediation worker with exact findings, require a local commit, rerun the affected tests, and obtain a fresh Terra Ultra review before proceeding.
- [ ] **Step 8: Final clean-state check.** Confirm the dedicated repository is clean on `main`, no remote exists, no changes occurred in `/Users/andrewgordon/Documents/Local AI TPS Optimization`, and all required evidence paths/results are recorded for the final handoff.

## Coordinator review gates

For every bounded planning, implementation, test, setup, documentation, or
remediation task, the coordinator dispatches a fresh Luna Max worker and waits
for the exact report fields `STATUS`, `FILES_CHANGED`, `TESTS_RUN`, `RESULT`,
`CONCERNS`, and `COMMIT`. The worker must make a local commit. The coordinator
never runs simultaneous writers. After each writer, a fresh Terra Ultra worker
reviews the real diff and fresh test output. Terra must return READY with zero
Critical or Important findings and the repository must be clean before the next
writer starts. Any Critical or Important finding is remediated by a fresh Luna
Max worker with the exact finding and current line reference, followed by a
fresh Terra Ultra review; repeat until READY. The final completion claim
requires all offline/live gates, a final Terra Ultra READY, clean Git status, no
remote, and untouched historical repository state.
