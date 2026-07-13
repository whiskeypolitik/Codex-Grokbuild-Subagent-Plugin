# GrokBuild Codex Plugin

- Production bridge startup uses `plugins/grokbuild-subagent/scripts/launch_server.sh`, which accepts only an absolute `GROKBUILD_PYTHON` override and otherwise checks executable Python 3.10+ in `/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, `/usr/bin/python3`, then `PATH` `python3`; production imports only the Python standard library.
- Keep the public MCP surface to `grok_review` and `grok_task`.
- Preserve the approval, sandbox, and capability contract: `grok_review` is read-only with zero outer approval prompts; `grok_task` has exactly one outer approval before the child receives Grok's complete normal capabilities in the workspace sandbox with `--always-approve`. Do not add tool allowlists, deny flags, capability-disabling flags, or an internal turn cap.
- Keep generated private run artifacts under `$HOME/Library/Application Support/grokbuild-subagent/runs`. Do not directly project raw child output, prompts, frames, tool input/output, stderr, session IDs, or environment values; bounded `final_message` text can repeat sensitive prompt, repository, or environment content and is not comprehensively redacted.
- Run plugin tests from `plugins/grokbuild-subagent`.
