# GrokBuild Codex Plugin

- Production bridge startup uses `plugins/grokbuild-subagent/scripts/launch_server.sh`, which accepts only an absolute `GROKBUILD_PYTHON` override and otherwise checks executable Python 3.10+ in `/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, `/usr/bin/python3`, then `PATH` `python3`; production imports only the Python standard library.
- Keep the public MCP surface to `grok_review` and `grok_task`.
- Preserve the corrected full-access Grok behavior: do not add tool allowlists, deny flags, capability-disabling flags, or an internal turn cap.
- Keep generated private run artifacts under `$HOME/Library/Application Support/grokbuild-subagent/runs` and never return raw child output or secrets.
- Run plugin tests from `plugins/grokbuild-subagent`.
