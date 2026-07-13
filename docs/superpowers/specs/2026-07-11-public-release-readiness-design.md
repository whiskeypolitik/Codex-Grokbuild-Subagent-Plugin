# GrokBuild Codex Plugin Public-Release Readiness Design

**Status:** Approved direction; implementation pending

## Objective

Prepare the private repository for an eventual portable public beta as an
installable macOS Codex plugin. The primary path must work for ordinary
Mac/Codex users who have Codex, Grok CLI, and a compatible Python installed. A
concise contributor and tinkering path must make the bridge easy to inspect and
modify without weakening its security contract.

The repository remains private until the user separately authorizes a visibility
change.

## Product boundary

The public MCP surface remains exactly `grok_review` and `grok_task`. This work
does not change the ACP schema, ACP semantics, approval behavior, sandbox
behavior, private run artifacts, process cleanup, timeouts, fixed bounds, or
Grok's normal capability surface.

In particular, `grok_review` remains read-only and outer-approval-free, while
`grok_task` keeps one outer approval, the workspace sandbox, and the child's
normal capabilities after approval.

This release-readiness slice must not add telemetry, network calls, runtime
dependencies, tool filters, capability-disabling flags, internal turn limits,
automatic worktrees, or speculative hardening.

## Authority and document lifecycle

For this slice, the user-approved decisions in this design have highest
precedence for portability, public-repository surface, CI, and verification.
They supersede conflicting interpreter-selection, `.mcp.json` command/cwd, Grok
path, and public-readiness acceptance text in active documents. The active ACP
design remains binding for the ACP schema, bounds, approvals, sandbox, cleanup,
failure, and public-result contracts that this design explicitly leaves
unchanged.

`AGENTS.md` remains active for all other repository rules. Its production-launch
statement must be updated to describe the portable launcher; it is not silently
ignored. Its standard-library production rule, two-tool surface, full-access
behavior, and private-artifact rules remain binding. The active ACP plan is
implementation guidance subordinate to this design and the retained ACP
contracts. The active plugin README is the user-facing mirror, not a competing
authority, and must match both.

During implementation, update these exact active sections together:

- `AGENTS.md`: production interpreter/launch guidance.
- `docs/superpowers/specs/2026-07-11-grokbuild-acp-bridge-design.md`:
  `Product boundary`, `Launch and safety`, and `Acceptance boundary` launch,
  path, and verification text; retain its ACP protocol/runtime contracts.
- `docs/superpowers/plans/2026-07-11-grokbuild-acp-bridge.md`: `Shared
  contract`, Gate 2 verification, Gate 3 framing/final verification, and
  `Cross-document self-review` launch/path/acceptance text.
- `plugins/grokbuild-subagent/README.md`: installation, runtime, and
  verification/acceptance sections.

The prior ACP Gate 3 live review/task exercise is labeled as ACP-cutover
acceptance evidence, not a mandatory gate for this public-readiness change.
The 2026-07-10 design and plan are already historical/superseded and remain
unchanged in Git. Any other machine-specific instruction in an active command,
runtime contract, configuration example, or acceptance instruction must be
updated in the sections above or labeled as a non-normative historical note;
it is not an authority while stale. No Git history is rewritten.

## Audience

### Normal users

Normal users clone the repository, register its marketplace, install the plugin,
and start a fresh Codex task. Installation documentation must state the supported
platform and prerequisites, then provide copyable commands that do not contain a
specific user's home or checkout path.

### Contributors and tinkerers

Contributors get a separate development guide covering repository structure,
security invariants, focused tests, policy/smoke checks, and the process for
proposing changes. Tinkering must be explicit and local; the production bridge
must not gain hidden flexibility that changes its trust model.

## Portability design

### Plugin launch

The plugin-local `.mcp.json` will use this portable launch contract:

- command: `./scripts/launch_server.sh`
- cwd: `.`
- no machine-specific Python arguments

Codex resolves those relative paths from the installed plugin root. The launcher
will be a small POSIX `sh` program with no `eval`, remote execution, downloads,
or profile modification. It will choose an executable Python 3.10-or-newer
interpreter in this exact order:

1. The absolute executable named by `GROKBUILD_PYTHON`, when set (a relative
   value is not accepted).
2. `/opt/homebrew/bin/python3`.
3. `/usr/local/bin/python3`.
4. `/usr/bin/python3`.
5. `python3` resolved from `PATH`.

Each candidate must be executable and report Python 3.10 or newer. The launcher
fails with a concise actionable stderr message and nonzero exit when no
candidate passes, then uses `exec "$python" -m bridge.server`. Interpreter
discovery is the only new runtime configuration surface.

`plugins/grokbuild-subagent/scripts/launch_server.sh` must carry executable Git
mode `100755`. Codex invokes it directly from the plugin root using the exact
`.mcp.json` command and `cwd`; the launcher must preserve that cwd and inherited
environment, except for reading the optional `GROKBUILD_PYTHON`, and must not
require an explicit `sh` prefix. `exec` must preserve the server's exit status
and stderr. A direct-launch check must fail if a fresh copy loses the executable
bit or if startup returns an interpreter/version error.

### Grok executable

`runner.py` resolves Grok only as `Path.home() / ".grok/bin/grok"`. It does not
search `PATH` and does not accept a Grok binary override. This preserves the
fixed-binary security property while making the path portable across user
accounts.

### Marketplace identity

Rename the marketplace from `personal` to `grokbuild`. The plugin name and MCP
server name remain `grokbuild-subagent`. Installation and update documentation
must use the new marketplace identity consistently.

## Public repository surface

### `README.md`

The top-level README will contain:

- a one-paragraph purpose statement;
- an explicit unofficial-project disclaimer for OpenAI, xAI, Codex, and Grok;
- supported platform and prerequisites;
- installation, update, and uninstall steps;
- the unchanged two-tool approval, sandbox, and full-capability contract;
- local data/artifact behavior and the absence of bridge telemetry;
- concise troubleshooting;
- links to contributing, security, license, and technical documentation.

### `CONTRIBUTING.md`

The contribution guide will document Python requirements, focused test commands,
policy/smoke checks, security invariants, pull-request expectations, and how to
experiment without committing private run artifacts.

### `SECURITY.md`

The security policy will direct vulnerability reports to GitHub private security
advisories, identify `main` as the supported branch, prohibit public disclosure
of secrets or private child artifacts, and summarize the bridge's trust boundary.

### `LICENSE`

Use the standard MIT License with:

`Copyright (c) 2026 Andrew Gordon`

### Existing technical documentation

The plugin-level README remains the detailed runtime reference, but active
commands and paths become portable. The superseded 2026-07-10 design and plan
remain in Git as historical engineering records; they may retain original local
paths but must stay labeled historical. They are not rewritten, removed, or
history-scrubbed. The active 2026-07-11 ACP design and plan remain authoritative
only for the retained ACP contracts; their launch, path, and acceptance sections
are synchronized as specified above.

## Repository hygiene

Extend `.gitignore` only for common local artifacts that should never be
published: `.DS_Store`, editor state, coverage output, `.env` (while keeping
`.env.example` trackable), and local logs.

Before any visibility change, run a fresh secret scan over the current tree and
Git history, then verify that GitHub detects the MIT license and the default
branch is green. Active runtime/configuration and top-level user-facing docs
must not contain user-specific checkout or home paths. Internal engineering
plans may retain such a path only in a clearly labeled, non-normative
implementation-history note; active commands, runtime contracts, configuration
examples, and acceptance instructions may not. Explicitly historical documents
may retain their original paths.

## Continuous integration

Add one macOS GitHub Actions workflow using a supported Python version. CI will
run the unit suite, policy checker, MCP smoke test, plugin validation, and
`git diff --check` (installing only validation-time dependencies as needed). CI
must not invoke the live Grok CLI or require user credentials.

Implementation verification should use directly affected tests plus policy and
smoke checks. The remote macOS job may run the complete offline suite as the
public gate; unrelated local full-suite reruns are not required.

## Error handling and security

- Missing or old Python fails before the MCP server starts with a useful stderr
  message and nonzero exit.
- Missing or non-executable `$HOME/.grok/bin/grok` retains the existing typed
  bridge failure.
- The launcher passes no secrets on argv and logs no environment values.
- Review remains read-only and outer-approval-free.
- Task retains one outer approval and the child's normal capabilities.
- Private artifact files for prompts, transcripts, stderr, provenance, and
  results remain below `$HOME/Library/Application Support/grokbuild-subagent/runs`
  with private modes. Bounded structured result fields and safe artifact paths
  cross MCP; `final_message` may repeat sensitive prompt, repository, or
  environment content and is not comprehensively redacted.

## Testing and acceptance

Implementation follows TDD for each behavioral change:

1. A launcher policy test parses the production
   `plugins/grokbuild-subagent/scripts/launch_server.sh` and asserts the exact
   literal candidate order: `GROKBUILD_PYTHON`, `/opt/homebrew/bin/python3`,
   `/usr/local/bin/python3`, `/usr/bin/python3`, then `PATH` `python3`. It also
   rejects any additional candidate source, candidate-list override, or
   test-only production knob. This structural check is the proof of fixed-path
   precedence and never writes to global interpreter locations.
2. Bounded subprocess tests invoke the real launcher only through its approved
   public inputs: a valid absolute `GROKBUILD_PYTHON`, invalid/relative or
   non-executable overrides, a below-3.10 override, and a test-owned `PATH`
   `python3` wrapper. They verify exact module argv, minimum-version rejection,
   fallback, and the clear nonzero no-compatible-interpreter failure. Before
   each case, a bounded probe records which fixed candidates are actually
   compatible. If one is reachable, an invalid override must fall through to a
   later fixed candidate. If none is reachable, a compatible PATH wrapper must
   start the server and a below-3.10 PATH wrapper must produce the required
   failure. The matrix records which branch was reachable; it never claims an
   unavailable branch was exercised. Tests never replace fixed absolute paths,
   add a production selector seam, or invoke a second launcher contract.
3. A direct-launch check reads the plugin `.mcp.json`, proves repository mode
   `100755`, and invokes exactly its `command` and `cwd` (`./scripts/launch_server.sh`
   from the plugin root) without an explicit shell interpreter. It sends only
   the MCP initialize handshake and verifies startup/exit behavior through that
   configured contract; a copied launcher without its executable bit must fail
   the check.
4. Runner tests prove Grok resolves from the active home directory and remains
   fixed outside `PATH` lookup.
5. Metadata, docs, and policy tests prove relative MCP paths, the public
   marketplace name, exactly two tools, and no user-specific paths in active
   runtime/configuration/documentation files.
6. Existing affected ACP/server/runner tests, policy checks, MCP smoke, plugin
   validation, and diff hygiene pass.
7. A fresh independent review confirms no capability, approval, schema, bound,
   or cleanup regression.
8. Reinstall under a new cachebuster only when validating the packaging change
   and verify source/cache identity. No live Grok acceptance is required for
   this path/launcher portability change. An independent implementation reviewer
   may require a focused native acceptance only with a written finding that the
   actual diff changes bridge runtime semantics beyond this specified
   portability change, such as ACP, approval, sandbox, or child-invocation
   behavior. A portability-only diff cannot trigger live acceptance.

## Publication checklist

Readiness changes may be prepared and reviewed while the repository is private;
this design does not authorize a visibility change, release, or publication.
Making the repository public is a separate final action requiring explicit user
approval after:

- documentation and portability review pass;
- CI is green;
- secret scans are clean;
- installation from a fresh clone is proven;
- source/cache identity and any required native acceptance pass;
- repository description and topics are ready.

## Non-goals

- Changing repository visibility.
- Publishing a release or package.
- Supporting Windows or Linux.
- Replacing the Grok CLI or ACP transport.
- Adding new public tools or configuration knobs.
- Rewriting history to remove non-secret historical paths.
- Refactoring unrelated bridge code or padding test counts.
