# GrokBuild Codex Plugin

GrokBuild Codex Plugin is an unofficial macOS Codex plugin that delegates a read-only review or an explicitly approved implementation task to a local GrokBuild CLI through ACP v1. This repository is currently private and unpublished and is being prepared for an eventual public beta; repository visibility, release, and publication remain separate actions requiring explicit authorization. It is designed for a trusted personal workstation and keeps bridge results small to inspect.

> Unofficial project: this repository is not affiliated with or endorsed by OpenAI, xAI, Codex, or Grok.

## Supported platform and prerequisites

- macOS with Codex plugin support.
- Codex with local plugin marketplaces enabled.
- Grok CLI installed and executable at `$HOME/.grok/bin/grok`.
- Python 3.10 or newer. The launcher checks `GROKBUILD_PYTHON`, the supported fixed candidates, then `python3` from `PATH`.
- The plugin starts through `./scripts/launch_server.sh` with no machine-specific Python arguments.

## Install

From a clone of this repository:

```bash
REPO_ROOT="$(pwd)"
test -f "$REPO_ROOT/.agents/plugins/marketplace.json"
codex plugin marketplace add "$REPO_ROOT"
MARKETPLACE_NAME="$(python3 -c 'import json, pathlib, sys; print(json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))["name"])' "$REPO_ROOT/.agents/plugins/marketplace.json")"
codex plugin add "grokbuild-subagent@$MARKETPLACE_NAME"
```

Start a new Codex task after installation. The repository marketplace is named `grokbuild`; the plugin and MCP server remain `grokbuild-subagent`.

## Update

```bash
REPO_ROOT="$(pwd)"
test -z "$(git -C "$REPO_ROOT" status --porcelain)"
git -C "$REPO_ROOT" fetch --prune origin
git -C "$REPO_ROOT" merge --ff-only origin/main
test -z "$(git -C "$REPO_ROOT" status --porcelain)"
codex plugin marketplace add "$REPO_ROOT"
MARKETPLACE_NAME="$(python3 -c 'import json, pathlib, sys; print(json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))["name"])' "$REPO_ROOT/.agents/plugins/marketplace.json")"
codex plugin add "grokbuild-subagent@$MARKETPLACE_NAME"
```

Run this only from a clean clone. The fast-forward source update cannot overwrite local work, and the upstream maintainer—not an end user—commits any tracked cachebuster change required for packaging. Do not run a cachebuster helper or create a local manifest commit during a normal update. Start a new Codex task after an update.

## Uninstall

```bash
REPO_ROOT="$(pwd)"
MARKETPLACE_NAME="$(python3 -c 'import json, pathlib, sys; print(json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))["name"])' "$REPO_ROOT/.agents/plugins/marketplace.json")"
codex plugin remove "grokbuild-subagent@$MARKETPLACE_NAME"
```

## Safety and data behavior

The public MCP surface is exactly `grok_review` and `grok_task`. Review is read-only with zero outer approval prompts. Task has one outer approval, then uses the workspace sandbox and Grok's complete normal capabilities; the child runs with `--always-approve` only after that approval. The bridge adds no tool filters, capability-disabling flags, internal turn cap, telemetry, or network service. Prompts, ACP frames, stderr, provenance, and results stay in private artifacts below `$HOME/Library/Application Support/grokbuild-subagent/runs`; only validated result fields and safe artifact paths cross MCP. UTF-8 prompts are limited to 32 MiB, ACP frames to 64 MiB, and both-direction ACP bytes plus stderr share one demand-grown 1 GiB lifecycle budget. There is no separate stderr, final-message, or event-summary count cap. Shared-budget excess returns `OUTPUT_OVERFLOW`. Forwarded `final_message` text may repeat sensitive prompt, repository, or environment content and is not comprehensively redacted.

Grok work has no fixed plugin work deadline or fixed MCP call deadline. Reads remain cancellation-aware, and an explicit MCP cancellation or disconnect enters bounded child cleanup; that cleanup clock starts when cancellation or completion begins, never when work starts. Codex currently exposes only a finite numeric `tool_timeout_sec` override; omitting it restores the host's finite default. The manifest uses `3155760000` seconds (100 years) only as a host-compatibility override; it is not a plugin work deadline. The manifest keeps `startup_timeout_sec` at 30 seconds.

## Troubleshooting

- If Python is missing or too old, set `GROKBUILD_PYTHON` to an absolute executable Python 3.10+ path; relative values are rejected.
- If Grok is missing, install it at `$HOME/.grok/bin/grok`; the bridge does not search `PATH` for Grok.
- If Codex shows an older plugin, fast-forward the clean source clone, reinstall from `grokbuild`, and start a new task; an upstream cachebuster change is the only normal reinstall trigger.
- An approval not shown before task child startup is a host acceptance problem; do not infer approval from child flags or ACP messages.

## Documentation

- [Contributing](CONTRIBUTING.md)
- [Security](SECURITY.md)
- [MIT License](LICENSE)
- [Detailed plugin runtime reference](plugins/grokbuild-subagent/README.md)
- [ACP design](docs/superpowers/specs/2026-07-11-grokbuild-acp-bridge-design.md)
- [ACP implementation plan](docs/superpowers/plans/2026-07-11-grokbuild-acp-bridge.md)
