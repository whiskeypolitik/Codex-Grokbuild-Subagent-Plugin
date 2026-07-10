# GrokBuild Codex Plugin

- Production bridge code runs with `/opt/homebrew/bin/python3` and imports only the Python standard library.
- Keep the public MCP surface to `grok_review` and `grok_task`.
- Preserve the corrected full-access Grok behavior: do not add tool allowlists, deny flags, capability-disabling flags, or an internal turn cap.
- Keep generated private run artifacts under `$HOME/Library/Application Support/grokbuild-subagent/runs` and never return raw child output or secrets.
- Run plugin tests from `/Users/andrewgordon/Projects/grok-codex-plugin/plugins/grokbuild-subagent`.
