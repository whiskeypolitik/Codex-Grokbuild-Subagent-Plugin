# Security Policy

## Reporting a vulnerability

Please report vulnerabilities through [GitHub private security advisories](https://github.com/whiskeypolitik/grok-codex-plugin/security/advisories/new). Do not open a public issue for a security report.

## Supported branch

`main` is the supported branch for security fixes.

The supported public-beta platform is macOS. Windows and Linux are not supported.

## Disclosure rules

Do not permit public disclosure of credentials, secrets, private prompts, raw child output, ACP frames, stderr, provenance, or private run artifacts. Remove local artifacts before sharing diagnostics.

## Trust boundary

This is a trusted personal local bridge. Codex exposes exactly `grok_review` and `grok_task`; `grok_review` is read-only with zero outer approvals. `grok_task` has exactly one outer approval before child spawn, then launches the child with `--always-approve`, Grok's complete normal capabilities, and the workspace sandbox. Grok is resolved only from `$HOME/.grok/bin/grok`. The bridge adds no telemetry, network service, tool allowlist or deny filter, capability-disabling flag, or internal turn cap. Review enforces exactly three ordered same-live-PID sandbox checkpoints (after initialize, after `session/new`, and before `session/prompt`): canonical-root and tracked-probe reads must be allowed, while canonical-root create/write and tracked-probe writes must be denied. It captures exact bounded Git status bytes before spawn and after cleanup, then compares them byte-for-byte as a secondary mutation check. Every child outcome enters bounded process-group and stream cleanup: cancellation only on non-success when a session exists, close, TERM/KILL as needed, bounded wait/reap, stream close, and stderr-reader join. At the expired-budget edge, completed reap, thread exit, or pipe removal is not guaranteed. Public results contain bounded protocol-derived event summaries, `final_message` text, safe changed paths for tasks, and safe private artifact paths. `final_message` is bounded ACP `agent_message_chunk` text, not a summary; it may repeat sensitive prompt, repository, or environment content. Users must inspect and redact it before sharing. These bounds do not guarantee that secrets cannot cross MCP.
