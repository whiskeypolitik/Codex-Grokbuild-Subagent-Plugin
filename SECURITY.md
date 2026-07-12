# Security Policy

## Reporting a vulnerability

Please report vulnerabilities through [GitHub private security advisories](https://github.com/whiskeypolitik/grok-codex-plugin/security/advisories/new). Do not open a public issue for a security report.

## Supported branch

`main` is the supported branch for security fixes.

## Disclosure rules

Do not permit public disclosure of credentials, secrets, private prompts, raw child output, ACP frames, stderr, provenance, or private run artifacts. Remove local artifacts before sharing diagnostics.

## Trust boundary

This is a trusted personal local bridge. Codex exposes exactly `grok_review` and `grok_task`; review is read-only with zero outer approvals, while task requires one outer approval before a Grok child receives its normal capabilities in the workspace sandbox. Grok is resolved only from `$HOME/.grok/bin/grok`. The bridge adds no telemetry, network service, tool filter, capability-disabling flag, or internal turn cap. Public results contain only bounded protocol-derived summaries, safe changed paths for tasks, and safe private artifact paths.
