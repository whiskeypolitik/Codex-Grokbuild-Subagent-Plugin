# Contributing

GrokBuild Codex Plugin is an unofficial macOS project. Keep changes small, reviewable, and compatible with the approved ACP bridge contract.

## Development setup

- Use Python 3.10 or newer. Production bridge modules import only the standard library.
- Keep experiments in a disposable local worktree. Do not add Grok overrides, tool allowlists, capability-disabling flags, turn caps, telemetry, network calls, or automatic worktree management.
- Private prompts, transcripts, stderr, provenance, and results belong below `$HOME/Library/Application Support/grokbuild-subagent/runs`; never commit private run artifacts.

## Focused checks

From `plugins/grokbuild-subagent`:

```bash
python3 -m unittest -v tests.test_launcher tests.test_runner tests.test_plugin_metadata tests.test_docs tests.test_public_docs tests.test_repo_validator
python3 scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json
python3 scripts/mcp_smoke.py
python3 ../../.github/scripts/validate_plugin.py .
git diff --check
```

`tests.test_runner` includes a real `sandbox-exec` probe. When `sandbox_apply: Operation not permitted` under a nested or restricted macOS sandbox is the isolated failing check, the focused result is environmental `BLOCKED`, not PASS or FAIL; an unrestricted macOS host or CI run is authoritative. Any concurrent or other completed non-sandbox failure remains `FAIL`.

Focused local checks must not invoke live Grok or require credentials.

## Security invariants

- Keep exactly `grok_review` and `grok_task` public.
- Preserve zero review approvals, one task approval, the workspace sandbox, Grok's complete normal capability surface, and the inherited recursion marker.
- Preserve `Path.home() / ".grok/bin/grok"`, bounded ACP/Git streams, process-group cleanup, private artifacts, and bounded result projection.
- Do not directly project prompts, raw frames, tool input/output, stderr, secrets, session IDs, or environment values. Bounded `final_message` text may nevertheless repeat sensitive prompt, repository, or environment content; its credential-marker guard is not comprehensive redaction.

## Pull requests

Describe the changed contract, exact files, focused commands, expected evidence, and any concern. Include tests before implementation for behavioral changes. Do not change historical 2026-07-10 documents, rewrite history, change visibility, publish a release, or add unrelated refactors.

## Tinkering

Use a disposable local worktree and keep local run artifacts ignored. If an experiment would change ACP, approval, sandbox, cleanup, bounds, or child invocation, document the proposal before editing production code.
