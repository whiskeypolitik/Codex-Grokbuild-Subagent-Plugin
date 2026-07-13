# GrokBuild Public-Release Readiness Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the private GrokBuild Codex plugin portable and reviewable for a future macOS public beta without changing the ACP bridge contract, trust boundary, or publication state.

**Architecture:** Keep the existing ACP v1 client, contracts, server, sandbox checks, cleanup, bounds, approvals, and private-artifact behavior unchanged. Add one plugin-local POSIX launcher for Python discovery, make the fixed Grok path home-relative, synchronize active documentation, and add public repository metadata, focused checks, and one offline macOS CI gate.

**Tech Stack:** POSIX `sh`, Python 3.10+ standard library, JSON-RPC/ACP v1 over stdio, Git, Codex plugin metadata, `unittest`, and GitHub Actions on macOS.

## Global Constraints

- The repository stays private; this plan does not change visibility, publish a release, or publish a package.
- The public MCP surface remains exactly `grok_review` and `grok_task`; the plugin and MCP server name remains `grokbuild-subagent`.
- `.mcp.json` uses `command: "./scripts/launch_server.sh"`, `args: []`, `cwd: "."`, and no machine-specific Python arguments.
- `plugins/grokbuild-subagent/scripts/launch_server.sh` is POSIX `sh`, is committed with mode `100755`, preserves cwd and the inherited environment, and ends with `exec "$python" -m bridge.server`.
- Launcher candidate order is exact: absolute executable `GROKBUILD_PYTHON` when set, `/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, `/usr/bin/python3`, then executable `python3` from `PATH`; every candidate must report Python `3.10` or newer.
- `bridge/runner.py` resolves Grok only as `Path.home() / ".grok/bin/grok"`; it never searches `PATH` and accepts no Grok override.
- Review remains read-only with zero outer approvals; task retains one outer approval, the workspace sandbox, and Grok's complete normal capability surface after approval.
- Do not change ACP schema/semantics, bounds, deadlines, failure codes, sandbox probes, approval behavior, cleanup, recursion guard, worktree rules, result projection, private artifact permissions, or child flags. Do not add telemetry, network calls, runtime dependencies, tool filters, capability-disabling flags, internal turn caps, automatic worktrees, or speculative hardening.
- Production bridge code imports only the Python standard library. Validation-only tooling is repository-local and standard-library-only.
- Private artifact files for prompts, transcripts, stderr, provenance, and results remain under `$HOME/Library/Application Support/grokbuild-subagent/runs`; raw child output, prompts, frames, tool input/output, stderr, session IDs, and environment values are not directly projected. Bounded `final_message` text may repeat sensitive prompt, repository, or environment content and is not comprehensively redacted.
- The 2026-07-10 design and plan remain unchanged historical records. Task 1 updates every active launch/path/acceptance mirror before the first functional portability commit; no later functional task may begin while `AGENTS.md`, the active ACP design/plan, or the plugin README contradicts the approved public-readiness design.
- Behavioral launcher/runner changes use TDD with real public subprocess inputs; do not invent a production-only test selector or fake launcher seam.
- Local verification is focused only. The remote macOS workflow may run the complete offline suite once as the public gate; no redundant local full-suite rerun is required.
- No live Grok call is required for this portability-only change. A focused native acceptance is allowed only after an independent implementation reviewer writes a finding that the actual diff changes ACP, approval, sandbox, child-invocation, or other bridge runtime semantics.
- Documentation workflow is fixed: Luna Max writes every public/project document; the round document set is `AGENTS.md`, `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `LICENSE`, `docs/superpowers/specs/2026-07-11-grokbuild-acp-bridge-design.md`, `docs/superpowers/plans/2026-07-11-grokbuild-acp-bridge.md`, and `plugins/grokbuild-subagent/README.md`. Each available document receives a fresh Sol High review with the exact current file and governing contracts; after all available documents in a round, one fresh Sol xhigh receives every current document, every per-document report, the approved public-readiness design, retained ACP contracts, and a generated input manifest. Luna fixes every Critical/Important finding and repeats both layers; Sol reviewers never edit; handoff requires zero Critical/Important findings.
- The independent-review decision vocabulary is exact: `RUNTIME_SEMANTIC_CHANGE: YES|NO`, `PORTABILITY_ONLY: YES|NO`, `SEMANTIC_CATEGORIES: NONE|ACP|APPROVAL|SANDBOX|CHILD_INVOCATION|SCHEMA|BOUNDS|DEADLINES|CLEANUP|CAPABILITY|RESULT_PROJECTION|FAILURE_CODES|WORKTREE`, and `NATIVE_DECISION: ALLOWED|NOT_RUN|BLOCKED`. `ALLOWED` requires `RUNTIME_SEMANTIC_CHANGE: YES`, `PORTABILITY_ONLY: NO`, at least one category, a written rationale, and a bounded acceptance scope; `NOT_RUN` is required for a portability-only diff; missing or contradictory fields are `BLOCKED`.
- Publication evidence has field-level states `PASS`, `FAIL`, or `BLOCKED`: absent external producer/metadata is `BLOCKED`, an observed authoritative mismatch or completed failure is `FAIL`, and overall `READY` is possible only when every non-native mandatory field is `PASS` and the native fields are coherent (`ALLOWED` with acceptance `PASS`, or portability-only `NOT_RUN`/`NOT_RUN`). This plan must not claim `READY` or change visibility.
- Every source-changing task ends with a narrow review gate and a frequent commit containing only that task's staged paths; evidence-only Task 6 ends with its private report and makes no source commit.
- The read-only publication-prerequisite target is exact: repository description `Unofficial macOS Codex plugin bridge for trusted local GrokBuild review and approved implementation tasks.` and topic set `acp`, `codex`, `codex-plugin`, `grok`, `macos` (case-insensitive comparison after sorting). These values are checked only; no metadata mutation is authorized.

## Reusable document-review round contract

Task 1 runs the four-document authority round; Task 3 runs the one final eight-document round; Task 4 does not repeat an unchanged review. Create `.github/scripts/validate_doc_review.py` in Task 1 with this complete validation-only implementation:

```python
#!/usr/bin/env python3
import hashlib, re, stat, sys
from pathlib import Path
AUTHORITY = ("AGENTS.md", "docs/superpowers/specs/2026-07-11-grokbuild-acp-bridge-design.md", "docs/superpowers/plans/2026-07-11-grokbuild-acp-bridge.md", "plugins/grokbuild-subagent/README.md")
FINAL = AUTHORITY + ("README.md", "CONTRIBUTING.md", "SECURITY.md", "LICENSE")
SLUGS = ("AGENTS", "acp-design", "acp-plan", "plugin-readme", "root-readme", "contributing", "security", "license")
FINDING = re.compile(r"FINDING: severity=(CRITICAL|IMPORTANT|MINOR) path=\S+ line=[0-9]+ contract=\S+ remediation=.+")
def validate(round_root: Path, kind: str, repo_root: Path) -> int:
    documents = AUTHORITY if kind == "authority" else FINAL if kind == "final" else ()
    if not documents or stat.S_IMODE(round_root.stat().st_mode) != 0o700: return 2
    expected = {f"round-{kind}-sol-high-{slug}.md" for slug in SLUGS[:len(documents)]}
    expected.add(f"round-{kind}-sol-xhigh-interdoc.md")
    if {path.name for path in round_root.glob("*.md")} != expected: return 2
    rows = [line.split("\t") for line in (round_root / "input-manifest.tsv").read_text(encoding="utf-8").splitlines()]
    if any(len(row) != 3 for row in rows) or [row[0] for row in rows] != list(documents): return 2
    for relative, digest, mode in rows:
        path = repo_root / relative
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest: return 2
        if f"{stat.S_IMODE(path.stat().st_mode):04o}" != mode: return 2
    failed = False
    for name in sorted(expected):
        lines = (round_root / name).read_text(encoding="utf-8").splitlines()
        offset = 1 if name.endswith("interdoc.md") else 0
        if offset and (not lines or lines[0] != "SCOPE: INTER_DOCUMENT"): return 2
        if len(lines) < offset + 4 or not re.fullmatch(r"VERDICT: (READY|NOT_READY)", lines[offset]): return 2
        counts = {}
        for key, line in zip(("CRITICAL", "IMPORTANT", "MINOR"), lines[offset + 1:offset + 4], strict=True):
            match = re.fullmatch(fr"{key}: ([0-9]+)", line)
            if match is None: return 2
            counts[key] = int(match.group(1))
        observed = {key: 0 for key in counts}
        for line in lines[offset + 4:]:
            match = FINDING.fullmatch(line)
            if match is None: return 2
            observed[match.group(1)] += 1
        ready = counts["CRITICAL"] == counts["IMPORTANT"] == 0
        if observed != counts or lines[offset] != f"VERDICT: {'READY' if ready else 'NOT_READY'}": return 2
        failed |= not ready
    return 1 if failed else 0
def main() -> int:
    if len(sys.argv) != 4: return 2
    try:
        return validate(Path(sys.argv[1]).resolve(), sys.argv[2], Path(sys.argv[3]).resolve())
    except (OSError, UnicodeError, ValueError): return 2
if __name__ == "__main__":
    raise SystemExit(main())
```

Each report uses the validator's exact ordered header. Findings use uppercase severity and the exact `FINDING` grammar. Start every attempt from a fresh mode-0700 root with this function; no repair reuses an attempt root:

```bash
start_doc_round() {
  ROUND_ROOT=$(mktemp -d "$RUN_ROOT/public-doc-review-$ROUND-$KIND-attempt.XXXXXX")
  chmod 700 "$ROUND_ROOT"
  python3 - "$ROUND_ROOT/input-manifest.tsv" "$REPO_ROOT" "${ROUND_DOCS[@]}" <<'PY'
import hashlib, stat, sys
from pathlib import Path
output, root, *documents = map(Path, sys.argv[1:])
output.write_text("".join(f"{path}\t{hashlib.sha256((root / path).read_bytes()).hexdigest()}\t{stat.S_IMODE((root / path).stat().st_mode):04o}\n" for path in documents), encoding="utf-8")
PY
}
```

The exact authority invocation is:

```bash
set -eu
REPO_ROOT=$(git rev-parse --show-toplevel)
RUN_ROOT="$HOME/Library/Application Support/grokbuild-subagent/runs"
ROUND=authority
KIND=authority
ROUND_DOCS=(AGENTS.md docs/superpowers/specs/2026-07-11-grokbuild-acp-bridge-design.md docs/superpowers/plans/2026-07-11-grokbuild-acp-bridge.md plugins/grokbuild-subagent/README.md)
umask 077
mkdir -p "$RUN_ROOT"; chmod 700 "$RUN_ROOT"
start_doc_round
```

The exact final invocation is the same except:

```bash
ROUND=final
KIND=final
ROUND_DOCS=(AGENTS.md docs/superpowers/specs/2026-07-11-grokbuild-acp-bridge-design.md docs/superpowers/plans/2026-07-11-grokbuild-acp-bridge.md plugins/grokbuild-subagent/README.md README.md CONTRIBUTING.md SECURITY.md LICENSE)
start_doc_round
```

Authority produces `round-authority-sol-high-{AGENTS,acp-design,acp-plan,plugin-readme}.md` plus `round-authority-sol-xhigh-interdoc.md`; final uses `round-final-sol-high-{AGENTS,acp-design,acp-plan,plugin-readme,root-readme,contributing,security,license}.md` plus `round-final-sol-xhigh-interdoc.md`. Run `python3 "$REPO_ROOT/.github/scripts/validate_doc_review.py" "$ROUND_ROOT" "$KIND" "$REPO_ROOT"`: exit `0` is PASS, exit `1` is a valid positive Critical/Important result requiring Luna repair and a fresh attempt, and exit `2` is BLOCKED. After final exit `0`, publish only its pointer atomically:

```bash
POINTER="$RUN_ROOT/public-readiness-final-doc-review-root.txt"
TEMP_POINTER="$RUN_ROOT/.public-readiness-final-doc-review-root.$$.tmp"
printf '%s\n' "$ROUND_ROOT" > "$TEMP_POINTER"
chmod 600 "$TEMP_POINTER"
mv -f "$TEMP_POINTER" "$POINTER"
```

---

## File Map

| Path | Action | Responsibility |
| --- | --- | --- |
| `.agents/plugins/marketplace.json` | Modify | Rename the repository marketplace to `grokbuild` while retaining the local relative plugin source and policy. |
| `.gitignore` | Modify | Ignore only common local OS/editor/coverage/environment/log artifacts while keeping `.env.example` trackable and preserving private-run ignores. |
| `AGENTS.md` | Modify in Task 1 | Replace the machine-specific production launch statement with the portable launcher contract before functional portability work. |
| `README.md` | Create | Public installation, update, uninstall, safety, local-artifact, troubleshooting, disclaimer, and documentation links. |
| `CONTRIBUTING.md` | Create | Contributor/tinkering setup, focused checks, invariants, pull-request expectations, and private-artifact hygiene. |
| `SECURITY.md` | Create | Private-advisory reporting, supported branch, disclosure rules, and trust-boundary summary. |
| `LICENSE` | Create | Standard MIT text with `Copyright (c) 2026 Andrew Gordon`. |
| `.github/scripts/validate_doc_review.py` | Create in Task 1 | Single strict validator for authority/final review manifests, reports, findings, and current document hashes. |
| `.github/workflows/macos.yml` | Create | One macOS offline CI job for validation, the complete unit suite once, policy, smoke, and event-aware committed-diff hygiene. |
| `.github/scripts/validate_plugin.py` | Create | Narrow standard-library packaging validator for manifest/config shape, required files, and the relative executable launcher contract. |
| `docs/superpowers/specs/2026-07-11-grokbuild-acp-bridge-design.md` | Modify in Task 1 | Synchronize active `Product boundary`, `Launch and safety`, and `Acceptance boundary` portability/verification text, including every stale absolute command/path. |
| `docs/superpowers/plans/2026-07-11-grokbuild-acp-bridge.md` | Modify in Task 1 | Synchronize `Shared contract`, every active verification command, Gate 3 framing/final verification, and `Cross-document self-review`; remove all stale absolute commands without changing ACP contracts. |
| `plugins/grokbuild-subagent/.mcp.json` | Modify | Adopt the exact relative launcher/cwd contract while retaining tools, approvals, and 30/300-second timeouts. |
| `plugins/grokbuild-subagent/.codex-plugin/plugin.json` | Modify | Keep identity and companion reference; refresh one cachebuster only when packaging verification requires reinstall. |
| `plugins/grokbuild-subagent/README.md` | Modify in Task 1 | Portable detailed runtime reference, installation/update commands, retained ACP markers/details, focused offline checks, and non-mandatory live-acceptance boundary. |
| `plugins/grokbuild-subagent/bridge/runner.py` | Modify | Resolve Grok from `Path.home() / ".grok/bin/grok"` without changing ACP execution semantics. |
| `plugins/grokbuild-subagent/scripts/launch_server.sh` | Create | Select Python 3.10+ using the exact approved candidate order and `exec` the existing server. |
| `plugins/grokbuild-subagent/scripts/check_plugin_policy.py` | Modify | Validate relative launcher/cwd/args and retain exact two-tool/full-capability source checks. |
| `plugins/grokbuild-subagent/scripts/mcp_smoke.py` | Modify | Assert portable MCP metadata while retaining fake-ACP protocol, cancellation, projection, and cleanup evidence. |
| `plugins/grokbuild-subagent/tests/fixtures/codex-mcp-get.json` | Modify | Fixture for portable command, empty args, relative cwd, exact tools, approvals, and timeouts. |
| `plugins/grokbuild-subagent/tests/test_launcher.py` | Create | Structural and bounded subprocess tests for candidate order, version floor, fallback, direct configured launch, and mode. |
| `plugins/grokbuild-subagent/tests/test_runner.py` | Modify | Assert home-relative Grok path; leave ACP command/environment/cleanup/sandbox tests intact. |
| `plugins/grokbuild-subagent/tests/test_plugin_metadata.py` | Modify | Assert marketplace identity, relative MCP contract, cachebuster shape, exact tools, approvals, and host timeouts. |
| `plugins/grokbuild-subagent/tests/test_docs.py` | Modify in Task 1 | Keep every retained ACP documentation marker, assert portable active mirrors, and invoke policy/smoke with `sys.executable`. |
| `plugins/grokbuild-subagent/tests/test_public_docs.py` | Create | Assert root public documents, required sections, no user-specific paths, and historical retention. |
| `plugins/grokbuild-subagent/tests/test_repo_validator.py` | Create | Run the repo-local validator against the real plugin and one temporary invalid MCP fixture. |
Historical 2026-07-10 design/plan files and existing ACP/contract/server/sandbox/fake-peer tests are read or exercised but never modified.

## Task 1: Synchronize active authority and add the portable launcher

**Files:**

- Modify: `AGENTS.md`, `docs/superpowers/specs/2026-07-11-grokbuild-acp-bridge-design.md`, `docs/superpowers/plans/2026-07-11-grokbuild-acp-bridge.md`, `plugins/grokbuild-subagent/README.md`, `plugins/grokbuild-subagent/.mcp.json`, `plugins/grokbuild-subagent/bridge/runner.py`, `plugins/grokbuild-subagent/tests/test_docs.py`, and `plugins/grokbuild-subagent/tests/test_runner.py`.
- Create: `plugins/grokbuild-subagent/scripts/launch_server.sh` (mode `100755`), `plugins/grokbuild-subagent/tests/test_launcher.py`, and `.github/scripts/validate_doc_review.py`.

**Interfaces:**

- Consumes: the approved public-readiness authority, existing ACP v1 docs/runtime, `bridge.server`, `runner.ACP_COMMAND`, `Path.home()`, and host environment.
- Produces: one authority-synchronized first portability commit, directly executable `./scripts/launch_server.sh` that starts `python -m bridge.server` with no extra arguments, relative `.mcp.json`, and `runner.GROK_BIN == Path.home() / ".grok/bin/grok"`.

Before editing any Task 1 path, record the immutable implementation baseline from a clean worktree. Do not overwrite an existing baseline:

```bash
set -eu
BASELINE_ROOT="$HOME/Library/Application Support/grokbuild-subagent/runs"
BASELINE_FILE="$BASELINE_ROOT/public-readiness-baseline.txt"
mkdir -p "$BASELINE_ROOT"
chmod 700 "$BASELINE_ROOT"
test -z "$(git status --porcelain)"
test ! -e "$BASELINE_FILE"
BASE_SHA="$(git rev-parse --verify HEAD^{commit})"
printf 'base_sha=%s\n' "$BASE_SHA" > "$BASELINE_FILE"
chmod 600 "$BASELINE_FILE"
```

The baseline file is private evidence and must remain unchanged through all six tasks.

- [ ] **Step 1: Write the authority RED assertions before any functional edit.** In `tests/test_docs.py`, keep the existing ACP assertions and add `import sys`, `REPO_ROOT = PLUGIN_ROOT.parents[1]`, and this complete method body. Replace both hard-coded `/opt/homebrew/bin/python3` subprocess executables with `sys.executable`; do not change their arguments or assertions.

```python
    def test_portable_active_mirrors_and_historical_retention(self) -> None:
        requirements = {
            "AGENTS.md": ("plugins/grokbuild-subagent/scripts/launch_server.sh", "GROKBUILD_PYTHON"),
            "docs/superpowers/specs/2026-07-11-grokbuild-acp-bridge-design.md": ("./scripts/launch_server.sh", 'Path.home() / ".grok/bin/grok"', "No live Grok acceptance is required"),
            "docs/superpowers/plans/2026-07-11-grokbuild-acp-bridge.md": ("packaging portability and optional native acceptance", "Do not run live Grok by default"),
            "plugins/grokbuild-subagent/README.md": ("./scripts/launch_server.sh", 'Path.home() / ".grok/bin/grok"', "never invoke live Grok"),
            "plugins/grokbuild-subagent/.mcp.json": ("./scripts/launch_server.sh", '"cwd": "."'),
        }
        for relative, markers in requirements.items():
            text = (REPO_ROOT / relative).read_text(encoding="utf-8")
            for marker in markers:
                self.assertIn(marker, text, f"{relative}: {marker}")
            self.assertNotIn("/Users/andrewgordon", text)
        for relative in (
            "docs/superpowers/specs/2026-07-10-grok-codex-plugin-repository-design.md",
            "docs/superpowers/plans/2026-07-10-grokbuild-mcp-subagent-bridge.md",
        ):
            self.assertIn("Historical / superseded", (REPO_ROOT / relative).read_text(encoding="utf-8"))
```

Create `tests/test_launcher.py` with the complete runnable test below. It uses only test-owned temporary wrappers; it never replaces a fixed candidate or adds a production selector seam.

```python
from __future__ import annotations
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
PLUGIN_ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = PLUGIN_ROOT / "scripts" / "launch_server.sh"
MCP = PLUGIN_ROOT / ".mcp.json"
FIXED = ("/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3")
VERSION_CHECK = "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"
EXPECTED_LAUNCHER_SHA256 = "19469ee8426dc508ccbf909dc31924212475adfad5aba34e5af39d1fd10cf429"
def handshake() -> bytes:
    return ('{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n{"jsonrpc":"2.0","id":2,"method":"shutdown","params":{}}\n{"jsonrpc":"2.0","method":"exit"}\n').encode()
def run_launcher(python: str | None, path: str | None = None, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[bytes]:
    env = dict(os.environ)
    env.pop("GROKBUILD_PYTHON", None)
    if python is not None:
        env["GROKBUILD_PYTHON"] = python
    if path is not None:
        env["PATH"] = path
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [os.fspath(LAUNCHER)], cwd=os.fspath(PLUGIN_ROOT), input=handshake(),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=5, check=False,
    )
class LauncherTests(unittest.TestCase):
    def fixed_compatible(self) -> bool:
        for candidate in FIXED:
            if not os.access(candidate, os.X_OK): continue
            try:
                result = subprocess.run(
                    [candidate, "-c", VERSION_CHECK], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
                )
            except OSError: continue
            if result.returncode == 0: return True
        return False
    @staticmethod
    def wrapper(directory: Path, name: str, body: str) -> Path:
        path = directory / name
        path.write_text("#!/bin/sh\nset -eu\n" + body, encoding="utf-8")
        path.chmod(0o755)
        return path
    def test_static_and_direct_configured_contract(self) -> None:
        text = LAUNCHER.read_text(encoding="utf-8")
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), EXPECTED_LAUNCHER_SHA256)
        server = json.loads(MCP.read_text(encoding="utf-8"))["mcpServers"]["grokbuild-subagent"]
        self.assertEqual(server["command"], "./scripts/launch_server.sh")
        self.assertEqual(server["args"], [])
        self.assertEqual(server["cwd"], ".")
        self.assertEqual(stat.S_IMODE(LAUNCHER.stat().st_mode), 0o755)
        direct = subprocess.run([os.fspath(PLUGIN_ROOT / server["command"])], cwd=os.fspath(PLUGIN_ROOT), input=handshake(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5, check=False)
        self.assertEqual(direct.returncode, 0, direct.stderr.decode("utf-8", "replace"))
    def test_valid_absolute_override_wins_and_logs_exact_final_argv(self) -> None:
        with tempfile.TemporaryDirectory(prefix="grokbuild-launcher-override-") as directory_name:
            directory = Path(directory_name)
            marker_log = directory / "marker.log"
            marker = self.wrapper(directory, "marker-python", 'printf "%s\\n" "$*" >> "$MARKER_LOG"\nexec "$REAL_PYTHON" "$@"\n')
            result = run_launcher(os.fspath(marker), extra_env={"MARKER_LOG": os.fspath(marker_log), "REAL_PYTHON": sys.executable})
            print("launcher branch: override")
            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
            self.assertTrue(marker_log.is_file())
            self.assertEqual(marker_log.read_text(encoding="utf-8").splitlines()[-1], "-m bridge.server")
    def test_valid_absolute_override_preserves_server_stderr_and_exit(self) -> None:
        with tempfile.TemporaryDirectory(prefix="grokbuild-launcher-failure-") as directory_name:
            marker = self.wrapper(Path(directory_name), "failure-python", 'if [ "${1:-}" = -c ]; then exec "$REAL_PYTHON" "$@"; fi\nprintf "%s\\n" "sentinel server stderr" >&2\nexit 73\n')
            result = run_launcher(os.fspath(marker), extra_env={"REAL_PYTHON": sys.executable})
        self.assertEqual(result.returncode, 73)
        self.assertIn(b"sentinel server stderr", result.stderr)
    def test_absolute_override_and_invalid_override_fallback_matrix(self) -> None:
        reachable = self.fixed_compatible()
        with tempfile.TemporaryDirectory(prefix="grokbuild-launcher-") as directory_name:
            directory = Path(directory_name)
            path_sentinel = directory / "path-selected"
            old = self.wrapper(directory, "old-python", "if [ \"${1:-}\" = -c ]; then exit 1; fi\nexit 91\n")
            below = self.wrapper(directory, "below-python", 'if [ "${1:-}" = -c ]; then exit 1; fi\nexec "$REAL_PYTHON" "$@"\n')
            nonexec = directory / "nonexec-python"
            shutil.copy2(sys.executable, nonexec)
            nonexec.chmod(0o644)
            self.wrapper(directory, "python3", 'printf "%s\\n" path >> "$PATH_SENTINEL"\nexec "$REAL_PYTHON" "$@"\n')
            for override in ("relative-python", os.fspath(nonexec), os.fspath(old), os.fspath(below)):
                result = run_launcher(override, os.fspath(directory), extra_env={"REAL_PYTHON": sys.executable, "PATH_SENTINEL": os.fspath(path_sentinel)})
                self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
                self.assertIn(b'"jsonrpc":"2.0"', result.stdout)
            if reachable:
                print("launcher branch: fixed")
                self.assertFalse(path_sentinel.exists())
            else:
                print("launcher branch: path")
                self.assertTrue(path_sentinel.is_file())
    def test_below_310_path_wrapper_is_rejected_when_no_fixed_candidate_exists(self) -> None:
        reachable = self.fixed_compatible()
        with tempfile.TemporaryDirectory(prefix="grokbuild-launcher-old-path-") as directory_name:
            directory = Path(directory_name)
            self.wrapper(directory, "python3", 'if [ "${1:-}" = -c ]; then exit 1; fi\nexit 92\n')
            result = run_launcher(None, os.fspath(directory))
        if reachable:
            print("launcher branch: fixed")
            self.assertEqual(result.returncode, 0)
        else:
            print("launcher branch: no-compatible")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"no executable Python 3.10+ found", result.stderr)
    def test_copied_launcher_without_execute_bit_fails(self) -> None:
        with tempfile.TemporaryDirectory(prefix="grokbuild-launcher-copy-") as directory_name:
            copied = Path(directory_name) / "launch_server.sh"
            shutil.copy2(LAUNCHER, copied)
            copied.chmod(0o644)
            with self.assertRaises(PermissionError):
                subprocess.run([os.fspath(copied)], cwd=os.fspath(PLUGIN_ROOT), input=handshake(), check=False, timeout=5)
if __name__ == "__main__":
    unittest.main()
```

Before running the RED checks, add this exact method to `tests/test_runner.py`; it must fail against the unchanged absolute runner assignment while the separate environment, cleanup, sandbox, and timeout tests remain intact:

```python
    def test_exact_acp_command_and_no_old_argv(self) -> None:
        grok = Path.home() / ".grok/bin/grok"
        self.assertEqual(runner.GROK_BIN, grok)
        self.assertEqual(runner.ACP_COMMAND, [str(grok), "agent", "--no-leader", "--always-approve", "stdio"])
        self.assertNotIn("--prompt-file", runner.ACP_COMMAND)
        self.assertNotIn("--output-format", runner.ACP_COMMAND)
```

- [ ] **Step 2: Run the authority and launcher RED checks.**

```bash
cd plugins/grokbuild-subagent
python3 -m unittest -v tests.test_docs tests.test_launcher tests.test_runner
```

Expected: active documentation assertions fail on the old absolute authority text, launcher/config assertions fail while the command is still absolute or the launcher is absent, and the runner path assertion fails until the home-relative assignment is made. Do not alter ACP production behavior to manufacture a RED result.

The runner assertion must be present before the production edit: against the unchanged runner it fails on `GROK_BIN`/`ACP_COMMAND`, while the existing environment, cleanup, sandbox, and timeout tests remain the baseline. The launcher subprocess cases must use only the real public `.mcp.json` path and test-owned wrappers; no production selector or mock module is introduced.

Capture the asserted `launcher branch: override|fixed|path|no-compatible` output in private round evidence.

- [ ] **Step 3: Apply the exact authority transition before implementing functional launcher code.** Luna Max replaces only the portability-sensitive active text; the ACP schemas, bounds, approvals, sandbox checks, cleanup, failure codes, result projection, and child flags remain unchanged. The two 2026-07-10 files remain untouched.

In `AGENTS.md`, replace its production bullet with:

```markdown
- Production bridge startup uses `plugins/grokbuild-subagent/scripts/launch_server.sh`, which accepts only an absolute `GROKBUILD_PYTHON` override and otherwise checks executable Python 3.10+ in `/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, `/usr/bin/python3`, then `PATH` `python3`; production imports only the Python standard library.
```

Leave its two-tool, full-access, private-artifact, and test-directory rules unchanged except that the test-directory bullet is exactly `- Run plugin tests from \`plugins/grokbuild-subagent\`.`.

In the active ACP design, replace the first `Product boundary` bullet with:

```markdown
- Production starts through the plugin-local POSIX launcher `./scripts/launch_server.sh`, which selects executable Python 3.10+ in the exact order `GROKBUILD_PYTHON`, `/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, `/usr/bin/python3`, then `PATH` `python3`; production code imports only the Python standard library.
```

Replace `Launch and safety` with this portable command/path contract while retaining the following environment, sandbox, bounds, cleanup, and root paragraphs:

```markdown
The plugin-local `.mcp.json` invokes `./scripts/launch_server.sh` with `cwd: .` and no machine-specific Python arguments. The launcher preserves cwd and inherited environment, reads only an optional absolute `GROKBUILD_PYTHON`, checks the exact Python candidate order above, fails before MCP startup with a concise nonzero stderr message when no candidate is compatible, and executes `python -m bridge.server` with `exec`.

Both modes run `str(Path.home() / ".grok/bin/grok") agent --no-leader --always-approve stdio` with `shell=False`, `cwd=canonical_root`, stdio pipes, and `start_new_session=True`. The prompt is sent over ACP, not as a command-line argument. `runner.py` never searches `PATH` for Grok and accepts no Grok override.
```

Replace active ACP design `Acceptance boundary` item 3 with:

```markdown
3. Verify portable packaging with focused launcher/metadata tests, policy, MCP smoke, plugin validation, and the remote macOS offline suite. No live Grok acceptance is required for this portability-only change. The earlier ACP Gate 3 live review/task exercise is ACP-cutover evidence, not a public-readiness gate. The independent implementation review must emit the exact `RUNTIME_SEMANTIC_CHANGE`, `PORTABILITY_ONLY`, `SEMANTIC_CATEGORIES`, and `NATIVE_DECISION` fields; native acceptance is authorized only for `RUNTIME_SEMANTIC_CHANGE: YES`, `PORTABILITY_ONLY: NO`, a non-`NONE` category, written rationale, and bounded scope. A portability-only diff records `NATIVE_DECISION: NOT_RUN`; missing or contradictory fields are `NATIVE_DECISION: BLOCKED`.
```

Prefix the following retained live-fixture paragraph with `ACP-cutover evidence (non-mandatory for this portability slice):`; it remains a historical operator fixture description, not a public-readiness instruction. Do not add a new live command or alter the ACP fixture contract.

In the active ACP plan, replace the opening absolute checkout sentence with `uses the plugin-local POSIX launcher and Python 3.10+ standard-library code`; replace the Shared contract child command with `str(Path.home() / ".grok/bin/grok") agent --no-leader --always-approve stdio`; and replace every active command block so it uses `cd plugins/grokbuild-subagent` and `python3`, never an absolute checkout or interpreter path. The stale active command set is the opening checkout/interpreter block, Gate 1's focused-test blocks, Gate 2 verification, Gate 3 install/reinstall commands, Gate 3 operator-fixture paths and task prompt, Gate 3 post-task commands, and Gate 3 final commands. Remove every local `unittest discover` invocation from Gate 1, Gate 2, and Gate 3; local verification is focused only. Gate 2 verification must be exactly:

```text
cd plugins/grokbuild-subagent
python3 -m unittest -v tests.test_acp tests.test_sandbox_pid tests.test_contracts tests.test_runner tests.test_server
python3 -m unittest -v tests.test_docs tests.test_plugin_metadata
python3 scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json
python3 scripts/mcp_smoke.py
python3 ../../.github/scripts/validate_plugin.py .
git diff --check
```

Replace the entire active ACP-plan `## Gate 3` section through its final command block with:

````markdown
## Gate 3 — packaging portability and optional native acceptance

Gate 3 changes no product code. Its required input is the revision-bound Task 6 evidence report at `$HOME/Library/Application Support/grokbuild-subagent/runs/public-readiness-$EVIDENCE_SHA.md`. Bind `$EVIDENCE_SHA` to the current `git rev-parse --verify HEAD^{commit}`: the filename and embedded `evidence_sha` must match that HEAD, the report must contain `status: READY`, and its mode must be `0600`; otherwise Gate 3 is not ready. Gate 3 runs only the focused offline checks below against the same current checkout. Do not run live Grok by default.

```text
cd plugins/grokbuild-subagent
python3 -m unittest -v tests.test_docs tests.test_plugin_metadata tests.test_launcher tests.test_runner
python3 scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json
python3 scripts/mcp_smoke.py
python3 ../../.github/scripts/validate_plugin.py .
git diff --check
test -z "$(git status --porcelain=v1 --untracked-files=all)"
```

Gate 3 passes only when the bound evidence report is accepted and every focused
command above succeeds, including empty index/worktree porcelain status for the
current `$EVIDENCE_SHA`.

The earlier ACP Gate 3 live review/task exercise remains ACP-cutover evidence, not a public-readiness gate. The independent implementation reviewer must use the exact `RUNTIME_SEMANTIC_CHANGE`, `PORTABILITY_ONLY`, `SEMANTIC_CATEGORIES`, and `NATIVE_DECISION` fields; only `RUNTIME_SEMANTIC_CHANGE: YES`, `PORTABILITY_ONLY: NO`, a non-`NONE` category, written rationale, and bounded scope may produce `NATIVE_DECISION: ALLOWED`. A portability-only diff produces `NATIVE_DECISION: NOT_RUN`; missing or contradictory fields produce `NATIVE_DECISION: BLOCKED`.
````

Replace `Cross-document self-review` with a comparison of the exact eight-document set (`AGENTS.md`, `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `LICENSE`, active ACP design, active ACP plan, and plugin README) plus the approved public-readiness design and retained ACP contracts, followed by `git diff --check` and `git status --short --branch`; reject stale active paths, contradictory approvals, unobserved host claims, placeholders, and a second transport. The active ACP plan must contain no `/Users/`, `/home/andrew`, or `/Applications/ChatGPT.app` after these replacements; the approved `/opt/homebrew/bin/python3` candidate remains valid documentation.

Replace the existing plugin README `## Installation and acceptance gates` section and all content after it with the following exact portable content, retaining only its ACP-only introduction and safe-result details before that heading:

````markdown
## Installation

From a clone, register the local `grokbuild` marketplace and install `grokbuild-subagent` by following the root [README](../../README.md). Start a new Codex task after installation or a cachebuster update.

## Update

From a clean clone, run the root README update procedure: fetch and fast-forward `origin/main`, reinstall with `codex plugin add`, and start a new task. End users do not run `update_plugin_cachebuster.py` or commit a tracked manifest change; an upstream packaging change supplies any new cachebuster. Keep the marketplace name `grokbuild` and plugin name `grokbuild-subagent` unchanged.

## Runtime contract

Codex invokes `./scripts/launch_server.sh` with `cwd: .` and no Python arguments. The launcher accepts only an absolute `GROKBUILD_PYTHON`, then checks `/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, `/usr/bin/python3`, and `PATH` `python3`; every candidate must be executable and report Python 3.10 or newer. It preserves cwd/environment and executes `python -m bridge.server`.

`runner.py` resolves Grok only as `Path.home() / ".grok/bin/grok"` and launches `agent --no-leader --always-approve stdio` over ACP. It never searches `PATH` for Grok and accepts no Grok override. Review sets `GROK_SANDBOX=read-only`; task removes inherited `GROK_SANDBOX`; both set `GROKBUILD_SUBAGENT_CHILD=1`. The child deadline is 240 seconds and the host deadline is 300 seconds. The existing ACP bounds, deadlines, cleanup, failure codes, safe projection, artifact permissions, three sandbox checks, and approval modes are unchanged.

## Offline verification

```bash
python3 -m unittest -v tests.test_docs tests.test_plugin_metadata tests.test_launcher tests.test_runner
python3 scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json
python3 scripts/mcp_smoke.py
python3 ../../.github/scripts/validate_plugin.py .
git diff --check
```

These focused checks use the fake ACP peer and never invoke live Grok or require credentials. The remote macOS workflow runs the complete offline suite exactly once.

## Acceptance boundary

Gate 1, Gate 2, and Gate 3 remain ACP-cutover terminology. Gate 3 packaging validation is not a live acceptance gate; record `BLOCKED` when a required external host or approval observation is absent. The implementation review must use `RUNTIME_SEMANTIC_CHANGE`, `PORTABILITY_ONLY`, `SEMANTIC_CATEGORIES`, and `NATIVE_DECISION`; a portability-only diff records `RUNTIME_SEMANTIC_CHANGE: NO`, `PORTABILITY_ONLY: YES`, `SEMANTIC_CATEGORIES: NONE`, and `NATIVE_DECISION: NOT_RUN`. Only `RUNTIME_SEMANTIC_CHANGE: YES`, `PORTABILITY_ONLY: NO`, a non-`NONE` category, written rationale, and bounded scope can produce `NATIVE_DECISION: ALLOWED`; missing or ambiguous fields are `NATIVE_DECISION: BLOCKED`.
````

- [ ] **Step 4: Create and prove the shared validator, then run the authority review.** Write `.github/scripts/validate_doc_review.py` from the reusable contract, mode `100755`. Run these two executable fixtures; they prove that a matching zero-finding round returns `0` and a matching one-Important-finding round returns `1`, not malformed/BLOCKED `2`:

```bash
python3 - "$REPO_ROOT" <<'PY'
import hashlib, importlib.util, os, stat, sys, tempfile
from pathlib import Path
repo = Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("validator", repo / ".github/scripts/validate_doc_review.py")
validator = importlib.util.module_from_spec(spec); spec.loader.exec_module(validator)
with tempfile.TemporaryDirectory() as name:
    root = Path(name); os.chmod(root, 0o700)
    rows = []
    for relative in validator.AUTHORITY:
        path = repo / relative
        rows.append(f"{relative}\t{hashlib.sha256(path.read_bytes()).hexdigest()}\t{stat.S_IMODE(path.stat().st_mode):04o}\n")
    (root / "input-manifest.tsv").write_text("".join(rows), encoding="utf-8")
    for slug in validator.SLUGS[:4]:
        (root / f"round-authority-sol-high-{slug}.md").write_text("VERDICT: READY\nCRITICAL: 0\nIMPORTANT: 0\nMINOR: 0\n", encoding="utf-8")
    (root / "round-authority-sol-xhigh-interdoc.md").write_text("SCOPE: INTER_DOCUMENT\nVERDICT: READY\nCRITICAL: 0\nIMPORTANT: 0\nMINOR: 0\n", encoding="utf-8")
    assert validator.validate(root, "authority", repo) == 0
    (root / "round-authority-sol-high-AGENTS.md").write_text("VERDICT: NOT_READY\nCRITICAL: 0\nIMPORTANT: 1\nMINOR: 0\nFINDING: severity=IMPORTANT path=AGENTS.md line=1 contract=fixture remediation=repair\n", encoding="utf-8")
    assert validator.validate(root, "authority", repo) == 1
PY
```

Run the reusable function-definition block and exact authority invocation in one shell. Each Sol High receives the exact current file plus the approved public-readiness design and retained ACP contracts; xhigh receives all four files, reports, contracts, and manifest. Run the validator. Luna Max fixes every Critical/Important finding, then starts a fresh attempt and repeats every report plus xhigh. Do not proceed until validation exits `0`.

- [ ] **Step 5: Run launcher RED, implement the exact launcher, and retain ACP assertions.** After Step 4, run the launcher tests again, create `scripts/launch_server.sh` with the complete content below, and set mode `755`:

```sh
#!/bin/sh
set -eu
version_check='import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'
is_compatible() {
    candidate=$1
    [ -x "$candidate" ] || return 1
    "$candidate" -c "$version_check" >/dev/null 2>&1
}
python=
if [ "${GROKBUILD_PYTHON+x}" = x ]; then
    case "$GROKBUILD_PYTHON" in
        /*) is_compatible "$GROKBUILD_PYTHON" && python=$GROKBUILD_PYTHON ;;
    esac
fi
if [ -z "$python" ]; then
    for candidate in /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
        if is_compatible "$candidate"; then
            python=$candidate
            break
        fi
    done
fi
if [ -z "$python" ]; then
    candidate=$(command -v python3 2>/dev/null || true)
    if [ -n "$candidate" ] && is_compatible "$candidate"; then
        python=$candidate
    fi
fi
if [ -z "$python" ]; then
    printf '%s\n' 'grokbuild-subagent: no executable Python 3.10+ found; set GROKBUILD_PYTHON to an absolute interpreter' >&2
    exit 1
fi
exec "$python" -m bridge.server
```

Replace `.mcp.json` with the exact relative server entry below while retaining every listed tool, approval, and timeout field:

```json
{
  "mcpServers": {
    "grokbuild-subagent": {
      "command": "./scripts/launch_server.sh",
      "args": [],
      "cwd": ".",
      "enabled_tools": ["grok_review", "grok_task"],
      "default_tools_approval_mode": "prompt",
      "tools": {
        "grok_review": {"approval_mode": "approve"},
        "grok_task": {"approval_mode": "prompt"}
      },
      "startup_timeout_sec": 30,
      "tool_timeout_sec": 300
    }
  }
}
```

In `bridge/runner.py`, replace only the fixed binary assignment with `GROK_BIN = Path.home() / ".grok/bin/grok"` and retain `ACP_COMMAND = [str(GROK_BIN), "agent", "--no-leader", "--always-approve", "stdio"]`. Keep the Step 1 runner assertion body and do not remove the separate environment, cleanup, sandbox, or timeout tests.

- [ ] **Step 6: Run launcher GREEN and commit the first portability boundary.**

```bash
cd plugins/grokbuild-subagent
python3 -m unittest -v tests.test_docs tests.test_launcher tests.test_runner
```

Expected: every focused test passes; direct configured launch exits `0`; copied non-executable launch fails; invalid/old overrides never win; the reachable fixed-candidate branch is recorded rather than fabricated. Commit all authority and launcher paths together:

```bash
git add AGENTS.md .github/scripts/validate_doc_review.py docs/superpowers/specs/2026-07-11-grokbuild-acp-bridge-design.md docs/superpowers/plans/2026-07-11-grokbuild-acp-bridge.md plugins/grokbuild-subagent/README.md plugins/grokbuild-subagent/tests/test_docs.py plugins/grokbuild-subagent/scripts/launch_server.sh plugins/grokbuild-subagent/.mcp.json plugins/grokbuild-subagent/bridge/runner.py plugins/grokbuild-subagent/tests/test_launcher.py plugins/grokbuild-subagent/tests/test_runner.py
git commit -m "feat: add portable plugin launcher"
```

Expected: one first portability commit contains every active authority mirror and functional launcher/runner change; no active document remains contradictory before Task 2.

## Task 2: Rename the marketplace and update policy/smoke metadata

**Files:** Modify `.agents/plugins/marketplace.json`, `plugins/grokbuild-subagent/scripts/check_plugin_policy.py`, `plugins/grokbuild-subagent/scripts/mcp_smoke.py`, `plugins/grokbuild-subagent/tests/fixtures/codex-mcp-get.json`, and `plugins/grokbuild-subagent/tests/test_plugin_metadata.py`.

**Interfaces:**

- Consumes: Task 1's relative `.mcp.json` and executable launcher; existing ACP smoke fake peer and policy checker.
- Produces: marketplace name `grokbuild`, machine-independent metadata fixture, and policy/smoke checks that still prove exactly two tools and the unchanged approval/full-capability contract.

- [ ] **Step 1: Write metadata RED assertions.** Extend `tests/test_plugin_metadata.py` with `REPO_ROOT = PLUGIN_ROOT.parents[1]` (the existing `PLUGIN_ROOT = Path(__file__).resolve().parents[1]` is the plugin directory). Add these complete methods to the existing `PluginMetadataTests` class; keep its cachebuster, exact-tool, approval, timeout, and fixture tests unchanged:

```python
    def test_marketplace_identity_and_relative_source(self) -> None:
        marketplace = json.loads((REPO_ROOT / ".agents/plugins/marketplace.json").read_text(encoding="utf-8"))
        self.assertEqual(marketplace["name"], "grokbuild")
        self.assertEqual(marketplace["interface"]["displayName"], "GrokBuild")
        plugin = marketplace["plugins"][0]
        self.assertEqual(plugin["name"], "grokbuild-subagent")
        self.assertEqual(plugin["source"], {"source": "local", "path": "./plugins/grokbuild-subagent"})
    def test_relative_mcp_launch_contract(self) -> None:
        server = json.loads((PLUGIN_ROOT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["grokbuild-subagent"]
        self.assertEqual(server["command"], "./scripts/launch_server.sh")
        self.assertEqual(server["args"], [])
        self.assertEqual(server["cwd"], ".")
```

- [ ] **Step 2: Run metadata RED checks.**

```bash
cd plugins/grokbuild-subagent
python3 -m unittest -v tests.test_plugin_metadata
python3 scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json
```

Expected: old `personal`/absolute metadata causes assertion or policy failure.

- [ ] **Step 3: Apply the exact metadata patches.** Set the marketplace root to `{"name":"grokbuild","interface":{"displayName":"GrokBuild"}}`; leave the plugin entry, relative source, `AVAILABLE`/`ON_INSTALL`, and `Productivity` unchanged. In `codex-mcp-get.json`, set `transport.command` to `"./scripts/launch_server.sh"`, `transport.args` to `[]`, and `transport.cwd` to `"."`; retain tools, approvals, and `30.0`/`300.0` timeouts.

In `check_plugin_policy.py`, set:

```python
EXPECTED_COMMAND = "./scripts/launch_server.sh"
EXPECTED_ARGS = []
EXPECTED_CWD = "."
```

After reading the fixture, also read `.mcp.json` and assert the same command/args/cwd, the exact two-tool map, and the existing approval/timeouts. Keep `_FORBIDDEN` and exact ACP command/source checks unchanged except for removing stale absolute command expectations.

Update `mcp_smoke.py` metadata assertions to the relative command, empty args, and `cwd == "."`; do not change its fake peer, ACP frames, three probe checks, cancellation, or cleanup evidence.

- [ ] **Step 4: Run metadata GREEN checks.**

```bash
cd plugins/grokbuild-subagent
python3 -m unittest -v tests.test_plugin_metadata
python3 scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json
python3 scripts/mcp_smoke.py
```

Expected: unit tests exit `0`, policy prints exactly `policy: PASS`, and smoke emits its existing JSON success/protocol-error/cancellation/cleanup evidence.

- [ ] **Step 5: Commit only the metadata/policy task.**

```bash
git add .agents/plugins/marketplace.json plugins/grokbuild-subagent/scripts/check_plugin_policy.py plugins/grokbuild-subagent/scripts/mcp_smoke.py plugins/grokbuild-subagent/tests/fixtures/codex-mcp-get.json plugins/grokbuild-subagent/tests/test_plugin_metadata.py
git commit -m "fix: make marketplace and policy metadata portable"
```

## Task 3: Add the public project documents

**Files:** Create `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `LICENSE`, and `plugins/grokbuild-subagent/tests/test_public_docs.py`.

**Interfaces:**

- Consumes: the Task 1/2 launcher, marketplace identity, two-tool approval contract, private artifact contract, and active ACP documentation.
- Produces: user-facing install/update/uninstall guidance, a separate contributor/tinkering path, security policy, MIT licensing, and tests proving public docs are portable and historical docs remain.

- [ ] **Step 1: Write the public-document RED test.** Create the complete `tests/test_public_docs.py` below. The test container and historical-retention assertion are required; do not leave the marker checks as top-level pseudocode.

```python
from __future__ import annotations
import unittest
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[3]
ACTIVE = tuple(REPO_ROOT / name for name in ("README.md", "CONTRIBUTING.md", "SECURITY.md", "LICENSE"))
HISTORICAL = (REPO_ROOT / "docs/superpowers/specs/2026-07-10-grok-codex-plugin-repository-design.md", REPO_ROOT / "docs/superpowers/plans/2026-07-10-grokbuild-mcp-subagent-bridge.md")
class PublicDocsTests(unittest.TestCase):
    def test_public_files_and_markers(self) -> None:
        for path in ACTIVE + HISTORICAL:
            self.assertTrue(path.is_file(), path)
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8").lower()
        contributing = (REPO_ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8").lower()
        security = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8").lower()
        license_text = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
        for marker in ("unofficial", "openai", "xai", "codex", "grok", "macos", "grok_review", "grok_task", "grokbuild", "telemetry", "troubleshooting", "uninstall"):
            self.assertIn(marker, readme)
        for marker in ("python 3.10", "unittest", "check_plugin_policy.py", "mcp_smoke.py", "security invariants", "private run", "pull request", "tinker"):
            self.assertIn(marker, contributing)
        for marker in ("private security advisories", "main", "public disclosure", "trust boundary"):
            self.assertIn(marker, security)
        self.assertIn("MIT License", license_text)
        self.assertIn("Copyright (c) 2026 Andrew Gordon", license_text)
        for path in ACTIVE:
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("/Users/", text)
            self.assertNotIn("/home/andrew", text)
    def test_historical_documents_are_retained_and_labeled(self) -> None:
        for path in HISTORICAL:
            self.assertIn("Historical / superseded", path.read_text(encoding="utf-8"))
if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the document RED test.**

```bash
cd plugins/grokbuild-subagent
python3 -m unittest -v tests.test_public_docs
```

Expected: failure because the four root documents do not yet exist.

- [ ] **Step 3: Create `README.md` with the following complete content.**

````markdown
# GrokBuild Codex Plugin

GrokBuild Codex Plugin is an unofficial macOS Codex plugin that delegates a read-only review or an explicitly approved implementation task to a local GrokBuild CLI through ACP v1. It is designed for a trusted personal workstation and keeps bridge results small and safe to inspect.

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

The public MCP surface is exactly `grok_review` and `grok_task`. Review is read-only with zero outer approval prompts. Task has one outer approval, then uses the workspace sandbox and Grok's complete normal capabilities; the child runs with `--always-approve` only after that approval. The bridge adds no tool filters, capability-disabling flags, internal turn cap, telemetry, or network service. Prompts, ACP frames, stderr, provenance, and results stay in private artifacts below `$HOME/Library/Application Support/grokbuild-subagent/runs`; only bounded safe result fields and safe artifact paths cross MCP.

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
````

- [ ] **Step 4: Create `CONTRIBUTING.md` with this complete content.**

````markdown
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

The macOS GitHub Actions job runs the complete offline unit suite once. Focused local checks must not invoke live Grok or require credentials.

## Security invariants

- Keep exactly `grok_review` and `grok_task` public.
- Preserve zero review approvals, one task approval, the workspace sandbox, Grok's complete normal capability surface, and the inherited recursion marker.
- Preserve `Path.home() / ".grok/bin/grok"`, bounded ACP/Git streams, process-group cleanup, private artifacts, and safe result projection.
- Do not expose prompts, raw frames, tool input/output, stderr, secrets, session IDs, or environment values.

## Pull requests

Describe the changed contract, exact files, focused commands, expected evidence, and any concern. Include tests before implementation for behavioral changes. Do not change historical 2026-07-10 documents, rewrite history, change visibility, publish a release, or add unrelated refactors.

## Tinkering

Use a disposable local worktree and keep local run artifacts ignored. If an experiment would change ACP, approval, sandbox, cleanup, bounds, or child invocation, document the proposal before editing production code.
````

- [ ] **Step 5: Create `SECURITY.md` with this complete content.**

```markdown
# Security Policy

## Reporting a vulnerability

Please report vulnerabilities through [GitHub private security advisories](https://github.com/whiskeypolitik/grok-codex-plugin/security/advisories/new). Do not open a public issue for a security report.

## Supported branch

`main` is the supported branch for security fixes.

## Disclosure rules

Do not permit public disclosure of credentials, secrets, private prompts, raw child output, ACP frames, stderr, provenance, or private run artifacts. Remove local artifacts before sharing diagnostics.

## Trust boundary

This is a trusted personal local bridge. Codex exposes exactly `grok_review` and `grok_task`; review is read-only with zero outer approvals, while task requires one outer approval before a Grok child receives its normal capabilities in the workspace sandbox. Grok is resolved only from `$HOME/.grok/bin/grok`. The bridge adds no telemetry, network service, tool filter, capability-disabling flag, or internal turn cap. Public results contain only bounded protocol-derived summaries, safe changed paths for tasks, and safe private artifact paths.
```

- [ ] **Step 6: Create `LICENSE` with the standard MIT text.**

```text
MIT License

Copyright (c) 2026 Andrew Gordon

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

- [ ] **Step 7: Run the public-document GREEN test and execute the final document review round.**

```bash
cd plugins/grokbuild-subagent
python3 -m unittest -v tests.test_public_docs
```

Expected: all existence, marker, path-hygiene, license, and historical-retention assertions pass. In one shell, run the reusable function-definition block and exact `ROUND=final`, `KIND=final`, eight-element invocation. Dispatch all eight Sol High reports and xhigh, then run `python3 "$REPO_ROOT/.github/scripts/validate_doc_review.py" "$ROUND_ROOT" final "$REPO_ROOT"`. On exit `1` or `2`, Luna repairs as applicable and starts a fresh attempt root; Sol reviewers never edit. Only after exit `0`, run the contract's atomic mode-0600 pointer commands.

- [ ] **Step 8: Commit only the root-document task.**

```bash
git add README.md CONTRIBUTING.md SECURITY.md LICENSE plugins/grokbuild-subagent/tests/test_public_docs.py
git commit -m "docs: add public project documentation"
```

## Task 4: Close the document integration round and verify consistency

**Files:**

- Modify: `plugins/grokbuild-subagent/tests/test_docs.py`
- Review/modify only when a document finding requires it: `AGENTS.md`, `docs/superpowers/specs/2026-07-11-grokbuild-acp-bridge-design.md`, `docs/superpowers/plans/2026-07-11-grokbuild-acp-bridge.md`, `plugins/grokbuild-subagent/README.md`, `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, and `LICENSE`

**Interfaces:**

- Consumes: Task 1's synchronized active authority, Task 2 metadata, Task 3 root documents, and the exact public-readiness design.
- Produces: a final document-harness consistency assertion; Task 3's final review round is authoritative and is not repeated here. No ACP/runtime changes and no local complete-suite run.

- [ ] **Step 1: Confirm the final review is present.** Run the shared validator exactly; exit `0` is PASS, `1` is FAIL, and `2` is BLOCKED. Do not dispatch a second unchanged round:

```bash
set -eu
REPO_ROOT=$(git rev-parse --show-toplevel)
RUN_ROOT="$HOME/Library/Application Support/grokbuild-subagent/runs"
POINTER="$RUN_ROOT/public-readiness-final-doc-review-root.txt"
test "$(stat -f '%Lp' "$POINTER")" = 600
FINAL_ROOT=$(cat "$POINTER")
test "$FINAL_ROOT" = "$(cd "$FINAL_ROOT" && pwd -P)"
case "$FINAL_ROOT" in "$RUN_ROOT"/public-doc-review-final-final-attempt.*) : ;; *) exit 2 ;; esac
python3 "$REPO_ROOT/.github/scripts/validate_doc_review.py" "$FINAL_ROOT" final "$REPO_ROOT"
```

- [ ] **Step 2: Add the final consistency RED assertion.** Add this complete method to `tests/test_docs.py` without changing its retained ACP tests or `sys.executable` subprocess calls:

```python
    def test_public_and_active_documents_share_one_portability_contract(self) -> None:
        requirements = {
            "AGENTS.md": ("plugins/grokbuild-subagent/scripts/launch_server.sh", "GROKBUILD_PYTHON", "grok_review", "grok_task"),
            "README.md": ("./scripts/launch_server.sh", "$HOME/.grok/bin/grok", "grok_review", "grok_task"),
            "CONTRIBUTING.md": ("Python 3.10", "check_plugin_policy.py", "live Grok", "private run"),
            "SECURITY.md": ("private security advisories", "trust boundary", "grok_review", "grok_task"),
            "LICENSE": ("MIT License", "Copyright (c) 2026 Andrew Gordon"),
            "docs/superpowers/specs/2026-07-11-grokbuild-acp-bridge-design.md": ("./scripts/launch_server.sh", 'Path.home() / ".grok/bin/grok"', "No live Grok acceptance is required"),
            "docs/superpowers/plans/2026-07-11-grokbuild-acp-bridge.md": ("packaging portability and optional native acceptance", "Do not run live Grok by default"),
            "plugins/grokbuild-subagent/README.md": ("./scripts/launch_server.sh", 'Path.home() / ".grok/bin/grok"', "never invoke live Grok"),
        }
        for relative, markers in requirements.items():
            text = (REPO_ROOT / relative).read_text(encoding="utf-8")
            for marker in markers:
                self.assertIn(marker, text, f"{relative}: {marker}")
            self.assertNotIn("/Users/andrewgordon", text)
            self.assertNotIn("/Applications/ChatGPT.app", text)
```

- [ ] **Step 3: Run the focused GREEN document gate.**

```bash
cd plugins/grokbuild-subagent
python3 -m unittest -v tests.test_docs tests.test_public_docs
git diff --check
```

Expected: all active/root/historical markers and the final cross-document contract pass; no complete suite is run locally. If the consistency method is the only changed path, commit it as:

```bash
git add plugins/grokbuild-subagent/tests/test_docs.py
git commit -m "docs: verify public document consistency"
```

If Luna repairs a document, repeat the exact final round in a fresh attempt, validate and atomically repoint it, then stage only that document with the assertion; leave both 2026-07-10 files untouched.

## Task 5: Add repository hygiene, CI, and a narrow packaging validator

**Files:**

- Modify: `.gitignore`
- Create: `.github/scripts/validate_plugin.py`
- Create: `.github/workflows/macos.yml`
- Create: `plugins/grokbuild-subagent/tests/test_repo_validator.py`
- Modify: `plugins/grokbuild-subagent/.codex-plugin/plugin.json` only through the cachebuster helper when reinstall verification is needed

**Interfaces:**

- Consumes: relative plugin metadata, executable launcher, exact two-tool contract, and standard-library runtime.
- Produces: deterministic local packaging validation and one remote macOS offline gate; no production dependency or runtime behavior changes.

- [ ] **Step 1: Write validator RED tests.** Create the complete `tests/test_repo_validator.py` below; it imports no production bridge module and tests the same exact version rule the validator enforces:

```python
from __future__ import annotations
import json, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
PLUGIN_ROOT = Path(__file__).resolve().parents[1]
VALIDATOR = PLUGIN_ROOT.parents[1] / ".github/scripts/validate_plugin.py"
class RepositoryValidatorTests(unittest.TestCase):
    def test_real_plugin_passes(self) -> None:
        result = subprocess.run([sys.executable, str(VALIDATOR), str(PLUGIN_ROOT)], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "plugin validation: PASS")
    def test_relative_command_failure_is_reported(self) -> None:
        with tempfile.TemporaryDirectory(prefix="grokbuild-validator-") as directory:
            copy = Path(directory) / "plugin"
            shutil.copytree(PLUGIN_ROOT, copy)
            path = copy / ".mcp.json"
            payload = json.loads(path.read_text(encoding="utf-8")); payload["mcpServers"]["grokbuild-subagent"]["command"] = "/tmp/server"
            path.write_text(json.dumps(payload), encoding="utf-8")
            result = subprocess.run([sys.executable, str(VALIDATOR), str(copy)], capture_output=True, text=True, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("relative launcher contract", result.stderr)
    def test_version_rule_is_exact_cachebuster_shape(self) -> None:
        with tempfile.TemporaryDirectory(prefix="grokbuild-validator-version-") as directory:
            copy = Path(directory) / "plugin"
            shutil.copytree(PLUGIN_ROOT, copy)
            path = copy / ".codex-plugin/plugin.json"
            payload = json.loads(path.read_text(encoding="utf-8")); payload["version"] = "0.1.1"
            path.write_text(json.dumps(payload), encoding="utf-8")
            result = subprocess.run([sys.executable, str(VALIDATOR), str(copy)], capture_output=True, text=True, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("manifest version", result.stderr)
if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run validator RED.**

```bash
cd plugins/grokbuild-subagent
python3 -m unittest -v tests.test_repo_validator
```

Expected: the real-plugin case fails because `.github/scripts/validate_plugin.py` does not exist.

- [ ] **Step 3: Create the narrow validator.** `.github/scripts/validate_plugin.py` must import only `json`, `re`, `stat`, `sys`, and `pathlib`; accept exactly one plugin-root argument; require `.codex-plugin/plugin.json`, `.mcp.json`, `bridge/server.py`, and `scripts/launch_server.sh`; require manifest name `grokbuild-subagent`, exact version shape `0.1.0+codex.` followed by fourteen decimal digits, and `mcpServers == "./.mcp.json"`; require only the relative MCP server command `./scripts/launch_server.sh`, args `[]`, and cwd `.` plus launcher mode `0o755`. Tool names, approval modes, timeouts, and full-capability policy remain in `check_plugin_policy.py` and metadata tests; the validator must not duplicate them. It must not implement a generic placeholder scan, fetch code, or import a user-specific Codex skill path. Print exactly `plugin validation: PASS` on success and one `plugin validation: FAIL: ...` line per failure.

Use this complete implementation:

```python
#!/usr/bin/env python3
from __future__ import annotations
import json, re, stat, sys
from pathlib import Path
VERSION = re.compile(r"^0\.1\.0\+codex\.[0-9]{14}$")
REQUIRED = (".codex-plugin/plugin.json", ".mcp.json", "bridge/server.py", "scripts/launch_server.sh")
def validate(root: Path) -> list[str]:
    failures = [f"missing required file {path}" for path in REQUIRED if not (root / path).is_file()]
    if failures: return failures
    try:
        manifest = json.loads((root / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
        mcp = json.loads((root / ".mcp.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return [f"invalid JSON: {exc}"]
    if not isinstance(manifest, dict) or manifest.get("name") != "grokbuild-subagent": failures.append("manifest name is not grokbuild-subagent")
    version = manifest.get("version") if isinstance(manifest, dict) else None
    if not isinstance(version, str) or VERSION.fullmatch(version) is None: failures.append("manifest version is not 0.1.0+codex. plus 14 digits")
    if not isinstance(manifest, dict) or manifest.get("mcpServers") != "./.mcp.json": failures.append("manifest mcpServers is not ./.mcp.json")
    try:
        server = mcp["mcpServers"]["grokbuild-subagent"]
    except (KeyError, TypeError):
        server = None
    if not isinstance(server, dict): failures.append("MCP server entry is missing")
    elif server.get("command") != "./scripts/launch_server.sh" or server.get("args") != [] or server.get("cwd") != ".": failures.append("relative launcher contract is invalid")
    if stat.S_IMODE((root / "scripts/launch_server.sh").stat().st_mode) != 0o755: failures.append("launcher mode is not 100755")
    return failures
def main() -> int:
    if len(sys.argv) != 2: print("usage: validate_plugin.py <plugin-root>", file=sys.stderr); return 2
    failures = validate(Path(sys.argv[1]).resolve())
    if failures:
        for failure in failures: print(f"plugin validation: FAIL: {failure}", file=sys.stderr)
        return 1
    print("plugin validation: PASS")
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: Extend `.gitignore` only with this exact block.** Preserve all existing entries:

```gitignore

# Common local OS/editor state
.DS_Store
.idea/
.vscode/
*.swp
*.swo

# Coverage output
.coverage
coverage.xml
htmlcov/

# Local environment and logs
.env
!.env.example
*.log
logs/
```

- [ ] **Step 5: Create the one macOS workflow.** `.github/workflows/macos.yml` must be:

```yaml
name: macOS offline validation
on:
  push:
  pull_request:
permissions:
  contents: read
jobs:
  offline:
    runs-on: macos-14
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - name: Validate plugin packaging
        run: python .github/scripts/validate_plugin.py plugins/grokbuild-subagent
      - name: Run complete offline unit suite once
        working-directory: plugins/grokbuild-subagent
        run: python -m unittest discover -s tests -v
      - name: Run policy checker
        working-directory: plugins/grokbuild-subagent
        run: python scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json
      - name: Run MCP smoke
        working-directory: plugins/grokbuild-subagent
        run: python scripts/mcp_smoke.py
      - name: Check committed event diff hygiene
        env:
          EVENT_NAME: ${{ github.event_name }}
          BEFORE_SHA: ${{ github.event.before }}
          BASE_SHA: ${{ github.event.pull_request.base.sha }}
          HEAD_SHA: ${{ github.event.pull_request.head.sha }}
          GITHUB_SHA: ${{ github.sha }}
        run: |
          set -eu
          if [ "$EVENT_NAME" = "pull_request" ]; then
            git diff --check --no-ext-diff "$BASE_SHA" "$HEAD_SHA"
          elif [ -n "$BEFORE_SHA" ] && [ "$BEFORE_SHA" != "0000000000000000000000000000000000000000" ]; then
            git diff --check --no-ext-diff "$BEFORE_SHA" "$GITHUB_SHA"
          else
            git diff --check --no-ext-diff "$GITHUB_SHA^" "$GITHUB_SHA"
          fi
```

The workflow installs no production dependency, invokes no live Grok, reads no credentials, runs the complete suite exactly once, and checks the pushed/PR committed range rather than a clean worktree.

- [ ] **Step 6: Run validator GREEN and inspect mode.**

```bash
cd plugins/grokbuild-subagent
python3 -m unittest -v tests.test_repo_validator
python3 ../../.github/scripts/validate_plugin.py .
stat -f '%Sp %N' scripts/launch_server.sh
```

Expected: validator tests pass, stdout is exactly `plugin validation: PASS`, the negative fixture reports only the relative-contract failure, and the launcher shows `-rwxr-xr-x`.

- [ ] **Step 7: Refresh the plugin cachebuster only when reinstall validation needs it.**

```bash
python3 "$HOME/.codex/skills/.system/plugin-creator/scripts/update_plugin_cachebuster.py" plugins/grokbuild-subagent
```

Expected: the manifest matches `^0\.1\.0\+codex\.[0-9]{14}$` with one replaced 14-digit suffix; never append a second suffix or change plugin identity.

- [ ] **Step 8: Commit only this task's paths.**

```bash
git add .gitignore .github/scripts/validate_plugin.py .github/workflows/macos.yml plugins/grokbuild-subagent/tests/test_repo_validator.py
git add plugins/grokbuild-subagent/.codex-plugin/plugin.json
git commit -m "ci: add macOS offline validation"
```

If no cachebuster was needed, omit the second `git add` line and the manifest remains untouched.

## Task 6: Run focused readiness verification and record private evidence

**Files:**

- Create privately: $HOME/Library/Application Support/grokbuild-subagent/runs/public-readiness-$EVIDENCE_SHA.md (never commit).
- Test only: the complete repository tree, Git history, private GitHub metadata, remote CI records, and local Codex plugin registration; no source edits are authorized.

**Interfaces:**

- Consumes: all prior task commits, the private GitHub repository, an externally produced CI run if available, a disposable fresh clone, the local installer, the exact final document-review pointer, and one fresh independent review.
- Produces: one revision-bound state file, focused local evidence, remote workflow/CI states, revision-bound fresh-clone/source/cache evidence, secret-scan evidence, publication-prerequisite fields, exact document-review evidence, exact implementation-review/native states, and one mode-0600 private report. No visibility, release, or publication action.

- [ ] **Step 1: Start one evidence session, capture the immutable revision, and run focused local checks.** Run all Task 6 steps in one shell session. Keep the real HOME unchanged. The state file is the sole cross-step state store and rejects duplicate or malformed states.

```bash
set -eu
REPO=whiskeypolitik/grok-codex-plugin
REPO_ROOT=$(git rev-parse --show-toplevel)
cd "$REPO_ROOT"
RUN_ROOT="$HOME/Library/Application Support/grokbuild-subagent/runs"
EVIDENCE_SHA=$(git rev-parse --verify HEAD^{commit})
BASELINE_FILE="$RUN_ROOT/public-readiness-baseline.txt"
STATE_FILE="$RUN_ROOT/public-readiness-state-$EVIDENCE_SHA.json"
REVISION_FILE="$RUN_ROOT/public-readiness-revisions-$EVIDENCE_SHA.txt"
FOCUSED_LOG="$RUN_ROOT/public-readiness-focused-$EVIDENCE_SHA.log"
umask 077
mkdir -p "$RUN_ROOT"
chmod 700 "$RUN_ROOT"
test ! -e "$STATE_FILE"
test ! -e "$FOCUSED_LOG"
record_state() {
  python3 - "$STATE_FILE" "$1" "$2" <<'PY'
import json
import os
import sys
from pathlib import Path
path, key, value = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
if not isinstance(state, dict) or key in state:
    raise SystemExit("duplicate or malformed state")
allowed = {"PASS", "FAIL", "BLOCKED", "NOT_RUN"}
if key == "native_decision":
    allowed = {"ALLOWED", "NOT_RUN", "BLOCKED"}
if value not in allowed:
    raise SystemExit("invalid state")
state[key] = value
temporary = path.with_suffix(".tmp")
temporary.write_text(json.dumps(state, sort_keys=True) + "\n", encoding="utf-8")
os.chmod(temporary, 0o600)
os.replace(temporary, path)
PY
}
BASE_SHA=
REVISION_OK=1
if test -n "$(git status --porcelain)"; then REVISION_OK=0; fi
if test -f "$BASELINE_FILE"; then
  BASE_SHA=$(awk -F= 'NF == 2 && $1 == "base_sha" {print $2}' "$BASELINE_FILE")
  if test -z "$BASE_SHA" || test "$BASE_SHA" = "$EVIDENCE_SHA" \
    || ! git cat-file -e "$BASE_SHA^{commit}" \
    || ! git merge-base --is-ancestor "$BASE_SHA" "$EVIDENCE_SHA"; then
    REVISION_OK=0
  fi
else
  REVISION_OK=0
fi
printf 'base_sha=%s\nevidence_sha=%s\n' "$BASE_SHA" "$EVIDENCE_SHA" > "$REVISION_FILE"
chmod 600 "$REVISION_FILE"
if test "$REVISION_OK" -eq 1; then record_state revision_integrity PASS; else record_state revision_integrity BLOCKED; fi
run_focused() {
  (
    cd "$REPO_ROOT/plugins/grokbuild-subagent" &&
    python3 -m unittest -v tests.test_launcher tests.test_runner tests.test_plugin_metadata tests.test_docs tests.test_public_docs tests.test_repo_validator &&
    python3 scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json &&
    python3 scripts/mcp_smoke.py &&
    python3 ../../.github/scripts/validate_plugin.py . &&
    git diff --check
  )
}
if run_focused >"$FOCUSED_LOG" 2>&1; then
  cat "$FOCUSED_LOG"
  record_state focused_local PASS
else
  cat "$FOCUSED_LOG"
  FAILURE_BLOCKS=$(awk '/^(FAIL|ERROR): / { count++ } END { print count + 0 }' "$FOCUSED_LOG")
  if rg -Fq 'sandbox_apply: Operation not permitted' "$FOCUSED_LOG" \
    && test "$FAILURE_BLOCKS" -eq 1; then
    record_state focused_local BLOCKED
  else
    record_state focused_local FAIL
  fi
fi
chmod 600 "$FOCUSED_LOG"
```

The baseline is the pre-Task-1 commit captured before any source edit. Missing, equal, non-ancestor, dirty, or reused revision state is BLOCKED; never substitute origin/main. Do not run unittest discover locally. The complete suite runs exactly once in remote CI. The exact `sandbox_apply: Operation not permitted` failure under a restricted nested macOS sandbox is environmental BLOCKED only when it is the isolated failing condition; an unrestricted macOS host or remote macOS CI result is authoritative. Any concurrent or other completed failure records FAIL and cannot become PASS.

- [ ] **Step 2: Verify active-path hygiene and historical retention.** Use a single no-output search and two explicit history checks:

```bash
if rg -n '/Users/|/home/andrew|/Applications/ChatGPT.app' \
  AGENTS.md README.md CONTRIBUTING.md SECURITY.md plugins/grokbuild-subagent/.mcp.json \
  plugins/grokbuild-subagent/README.md docs/superpowers/specs/2026-07-11-grokbuild-acp-bridge-design.md \
  docs/superpowers/plans/2026-07-11-grokbuild-acp-bridge.md >/dev/null; then
  record_state active_paths FAIL
else
  rc=$?
  if test "$rc" -eq 1; then record_state active_paths PASS; else record_state active_paths FAIL; fi
fi
if test -f docs/superpowers/specs/2026-07-10-grok-codex-plugin-repository-design.md \
  && test -f docs/superpowers/plans/2026-07-10-grokbuild-mcp-subagent-bridge.md; then
  record_state historical_docs PASS
else
  record_state historical_docs FAIL
fi
```

The search must be silent; the approved /opt/homebrew/bin/python3 candidate is allowed. Historical documents must remain present and untouched.

- [ ] **Step 3: Run fresh-tree and Git-history secret scans.** Use only the approved local scanner:

```bash
if ! command -v gitleaks >/dev/null 2>&1; then
  record_state secret_scan_tree BLOCKED
  record_state secret_scan_history BLOCKED
else
  if gitleaks detect --source . --redact --no-banner; then record_state secret_scan_tree PASS; else record_state secret_scan_tree FAIL; fi
  if gitleaks git --log-opts="--all" --redact --no-banner; then record_state secret_scan_history PASS; else record_state secret_scan_history FAIL; fi
fi
```

Unavailable gitleaks is BLOCKED; an observed finding is FAIL. Do not substitute an unbounded ad hoc scan.

- [ ] **Step 4: Consume, but do not produce, the remote macOS CI gate.** No push, dispatch, visibility change, release, or metadata mutation is authorized. Resolve the actual default branch and head; require that head to equal EVIDENCE_SHA. Fetch workflow bytes at EVIDENCE_SHA, never from the local working tree.

```bash
REMOTE_ROOT="$RUN_ROOT/public-readiness-remote-$EVIDENCE_SHA"
mkdir -p "$REMOTE_ROOT"
chmod 700 "$REMOTE_ROOT"
REMOTE_WORKFLOW_OK=0
if ! DEFAULT_BRANCH=$(gh api "repos/$REPO" --jq '.default_branch'); then
  record_state remote_default_branch BLOCKED
  record_state remote_head BLOCKED
  record_state remote_workflow BLOCKED
  record_state remote_ci BLOCKED
elif ! DEFAULT_HEAD_SHA=$(gh api "repos/$REPO/branches/$DEFAULT_BRANCH" --jq '.commit.sha'); then
  record_state remote_default_branch PASS
  record_state remote_head BLOCKED
  record_state remote_workflow BLOCKED
  record_state remote_ci BLOCKED
elif test "$DEFAULT_HEAD_SHA" != "$EVIDENCE_SHA"; then
  record_state remote_default_branch PASS
  record_state remote_head FAIL
  record_state remote_workflow BLOCKED
  record_state remote_ci BLOCKED
else
  record_state remote_default_branch PASS
  if gh api "repos/$REPO/contents/.github/workflows/macos.yml?ref=$EVIDENCE_SHA" --jq '.content' > "$REMOTE_ROOT/macos.yml.b64"; then
    if python3 - "$REMOTE_ROOT/macos.yml.b64" "$REMOTE_ROOT/macos.yml" <<'PY'
import base64
import sys
from pathlib import Path
encoded = "".join(Path(sys.argv[1]).read_text(encoding="utf-8").split())
Path(sys.argv[2]).write_bytes(base64.b64decode(encoded, validate=True))
PY
    then
      if python3 - "$REMOTE_ROOT/macos.yml" "$REPO_ROOT" "$EVIDENCE_SHA" <<'PY'
import hashlib
import re
import subprocess
import sys
from pathlib import Path
path, repo, sha = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
raw = path.read_bytes()
committed = subprocess.check_output(["git", "-C", repo, "show", f"{sha}:.github/workflows/macos.yml"])
text = raw.decode("utf-8")
jobs = text.split("\njobs:\n", 1)
names = re.findall(r"(?m)^\s{6}- name: (.+)$", text)
uses = re.findall(r"(?m)^\s{6}- uses: (\S+)$", text)
runs = re.findall(r"(?m)^\s{8}run: (.+)$", text)
required_names = [
    "Validate plugin packaging", "Run complete offline unit suite once", "Run policy checker",
    "Run MCP smoke", "Check committed event diff hygiene",
]
required_runs = [
    "python .github/scripts/validate_plugin.py plugins/grokbuild-subagent",
    "python -m unittest discover -s tests -v",
    "python scripts/check_plugin_policy.py tests/fixtures/codex-mcp-get.json",
    "python scripts/mcp_smoke.py", "|",
]
forbidden = re.compile(r"grok_review|grok_task|\.grok/bin/grok|bridge\.server|secrets\.|GITHUB_TOKEN|GH_TOKEN|api[_-]?key|authorization|bearer|pip install|brew install|npm install|codex plugin add|curl |wget ", re.I)
checks = (
    raw == committed,
    hashlib.sha256(raw).hexdigest() == "44f1c40cc7ee5a3f7f60b4c1ae3a4930d3a52423793c8ec578005d548a271570",
    len(jobs) == 2 and re.findall(r"(?m)^  ([A-Za-z0-9_-]+):\s*$", jobs[1]) == ["offline"],
    len(re.findall(r"(?m)^\s{4}runs-on: macos-14$", text)) == 1,
    len(re.findall(r'(?m)^\s{10}python-version: "3\.12"$', text)) == 1,
    names == required_names,
    uses == ["actions/checkout@v4", "actions/setup-python@v5"],
    runs == required_runs,
    text.count("unittest discover -s tests -v") == 1,
    all(token in text for token in (
        'git diff --check --no-ext-diff "$BASE_SHA" "$HEAD_SHA"',
        'git diff --check --no-ext-diff "$BEFORE_SHA" "$GITHUB_SHA"',
        'git diff --check --no-ext-diff "$GITHUB_SHA^" "$GITHUB_SHA"',
    )),
    forbidden.search(text) is None,
)
raise SystemExit(0 if all(checks) else 1)
PY
      then
        record_state remote_head PASS
        record_state remote_workflow PASS
        REMOTE_WORKFLOW_OK=1
      else
        record_state remote_head PASS
        record_state remote_workflow FAIL
        record_state remote_ci BLOCKED
      fi
    else
      record_state remote_head PASS
      record_state remote_workflow FAIL
      record_state remote_ci BLOCKED
    fi
  else
    record_state remote_head PASS
    record_state remote_workflow BLOCKED
    record_state remote_ci BLOCKED
  fi
fi
```

Only when remote_workflow is PASS, query runs for the exact EVIDENCE_SHA and default branch. Select one matching run; then inspect its status, conclusion, event, head SHA/branch, and exactly one successful offline job:

```bash
if test "$REMOTE_WORKFLOW_OK" -eq 1; then
  if gh run list --repo "$REPO" --workflow macos.yml --branch "$DEFAULT_BRANCH" --limit 20 \
    --json databaseId,headSha,status,conclusion,event,createdAt > "$REMOTE_ROOT/runs.json"; then
    if RUN_ID=$(python3 - "$REMOTE_ROOT/runs.json" "$EVIDENCE_SHA" <<'PY'
import json
import sys
from pathlib import Path
runs = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
matches = [item for item in runs if item.get("headSha") == sys.argv[2] and item.get("event") == "push"]
matches.sort(key=lambda item: item.get("createdAt", ""), reverse=True)
print(matches[0].get("databaseId", "") if matches else "")
PY
    ); then
      if test -n "$RUN_ID" && gh run view "$RUN_ID" --repo "$REPO" --json databaseId,headSha,headBranch,status,conclusion,event,jobs > "$REMOTE_ROOT/run.json"; then
      if python3 - "$REMOTE_ROOT/run.json" "$DEFAULT_BRANCH" "$EVIDENCE_SHA" <<'PY'
import json
import sys
from pathlib import Path
data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
branch, sha = sys.argv[2:]
offline = [job for job in data.get("jobs", []) if job.get("name") == "offline"]
if data.get("status") != "completed":
    raise SystemExit(2)
checks = (
    data.get("headSha") == sha, data.get("headBranch") == branch,
    data.get("event") == "push", data.get("conclusion") == "success",
    len(offline) == 1 and offline[0].get("conclusion") == "success",
)
raise SystemExit(0 if all(checks) else 1)
PY
      then
        record_state remote_ci PASS
      else
        rc=$?; if test "$rc" -eq 2; then record_state remote_ci BLOCKED; else record_state remote_ci FAIL; fi
      fi
    else
      record_state remote_ci BLOCKED
    fi
    else
      record_state remote_ci BLOCKED
    fi
  else
    record_state remote_ci BLOCKED
  fi
fi
```

Remote workflow PASS requires byte identity with both EVIDENCE_SHA and the exact Task 5 workflow digest, one offline job, two approved actions, five exact steps/commands, one complete suite, and three diff commands. Any extra or unsafe command is FAIL. Remote CI additionally requires the successful matching push/offline job; missing/running producer state is BLOCKED. Do not rerun the suite locally.

- [ ] **Step 5: Prove fresh-clone packaging and source/cache identity, with cleanup.** Review the documented clean `fetch` plus `merge --ff-only` update procedure; the actual packaging proof is the immutable-revision fresh clone and command-scoped temporary HOME/CODEX_HOME installer flow. Never change the real home, delete a real cache, or kill a process:

```bash
TMP_PARENT=$(mktemp -d -t grokbuild-public-readiness.XXXXXX)
CLONE_ROOT="$TMP_PARENT/grok-codex-plugin"
if git clone --no-checkout "https://github.com/$REPO.git" "$CLONE_ROOT" \
  && git -C "$CLONE_ROOT" fetch origin "$EVIDENCE_SHA" \
  && git -C "$CLONE_ROOT" checkout --detach "$EVIDENCE_SHA" \
  && test "$(git -C "$CLONE_ROOT" rev-parse HEAD)" = "$EVIDENCE_SHA"; then
  if python3 "$CLONE_ROOT/.github/scripts/validate_plugin.py" "$CLONE_ROOT/plugins/grokbuild-subagent"; then
    record_state fresh_clone_validation PASS
  else
    record_state fresh_clone_validation FAIL
  fi
else
  record_state fresh_clone_validation BLOCKED
fi
```

Install only in the command-scoped temporary home and compare the exact source/cache payload and modes:

```bash
if MARKETPLACE_NAME=$(python3 -c 'import json, pathlib, sys; print(json.loads(pathlib.Path(sys.argv[1]).read_text())["name"])' "$CLONE_ROOT/.agents/plugins/marketplace.json" 2>/dev/null); then :; else MARKETPLACE_NAME=; fi
if VERSION=$(python3 -c 'import json, pathlib, sys; print(json.loads(pathlib.Path(sys.argv[1]).read_text())["version"])' "$CLONE_ROOT/plugins/grokbuild-subagent/.codex-plugin/plugin.json" 2>/dev/null); then :; else VERSION=; fi
TEMP_HOME="$TMP_PARENT/home"
TEMP_CODEX_HOME="$TMP_PARENT/codex-home"
mkdir -p "$TEMP_HOME" "$TEMP_CODEX_HOME"
CACHE_ROOT="$TEMP_CODEX_HOME/plugins/cache/$MARKETPLACE_NAME/grokbuild-subagent/$VERSION"
if test -n "$MARKETPLACE_NAME" && test -n "$VERSION" && command -v codex >/dev/null 2>&1 \
  && HOME="$TEMP_HOME" CODEX_HOME="$TEMP_CODEX_HOME" codex plugin marketplace add "$CLONE_ROOT" > "$TMP_PARENT/install.log" 2>&1 \
  && HOME="$TEMP_HOME" CODEX_HOME="$TEMP_CODEX_HOME" codex plugin add "grokbuild-subagent@$MARKETPLACE_NAME" >> "$TMP_PARENT/install.log" 2>&1 \
  && HOME="$TEMP_HOME" CODEX_HOME="$TEMP_CODEX_HOME" codex plugin list --marketplace "$MARKETPLACE_NAME" --json > "$TMP_PARENT/plugin-list.json" 2> "$TMP_PARENT/list.log" \
  && test -d "$CACHE_ROOT"; then
  if python3 - "$TMP_PARENT/plugin-list.json" "$MARKETPLACE_NAME" "$VERSION" "$CLONE_ROOT/plugins/grokbuild-subagent" "$CACHE_ROOT" <<'PY'
import hashlib
import json
import stat
import sys
from pathlib import Path
list_file = Path(sys.argv[1])
marketplace, version = sys.argv[2:4]
source, cache = map(Path, sys.argv[4:6])
try:
    payload = json.loads(list_file.read_text(encoding="utf-8"))
except (OSError, json.JSONDecodeError):
    raise SystemExit(2)
if not isinstance(payload, (list, dict)):
    raise SystemExit(2)
entries = payload if isinstance(payload, list) else payload.get("plugins", [])
matches = [item for item in entries if isinstance(item, dict) and item.get("name") == "grokbuild-subagent" and item.get("marketplace") == marketplace and item.get("version") == version]
if len(matches) != 1:
    raise SystemExit(2)
def snapshot(root):
    result = {}
    for path in sorted(root.rglob("*")):
        mode = f"{stat.S_IMODE(path.lstat().st_mode):04o}"
        if path.is_symlink(): result[path.relative_to(root).as_posix()] = ("link", mode, path.readlink().as_posix())
        elif path.is_file(): result[path.relative_to(root).as_posix()] = ("file", mode, hashlib.sha256(path.read_bytes()).hexdigest())
        elif path.is_dir(): result[path.relative_to(root).as_posix()] = ("dir", mode, "")
    return result
raise SystemExit(0 if snapshot(source) == snapshot(cache) else 1)
PY
  then record_state source_cache_identity PASS
  else rc=$?; if test "$rc" -eq 2; then record_state source_cache_identity BLOCKED; else record_state source_cache_identity FAIL; fi
  fi
else
  record_state source_cache_identity BLOCKED
fi
```

Remove only the test-owned temporary tree:

```bash
if rm -rf "$TMP_PARENT" && test ! -e "$TMP_PARENT"; then record_state cleanup PASS; else record_state cleanup FAIL; fi
```

The fresh clone must be checked out at EVIDENCE_SHA. Installer output is private and command-scoped. Missing or ambiguous clone, installer, list, or cache state is BLOCKED. Cleanup removes only TMP_PARENT.

- [ ] **Step 6: Record publication prerequisites without changing repository metadata.** Store the private response and map each field directly:

```bash
METADATA_FILE="$RUN_ROOT/public-repo-metadata.json"
if gh repo view "$REPO" --json visibility,defaultBranchRef,licenseInfo,description,repositoryTopics > "$METADATA_FILE" 2> "$RUN_ROOT/public-repo-metadata.err" \
  && python3 - "$METADATA_FILE" "$RUN_ROOT/public-repo-metadata-state.tsv" <<'PY'
import json
import sys
from pathlib import Path
data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
description = "Unofficial macOS Codex plugin bridge for trusted local GrokBuild review and approved implementation tasks."
topics = {"acp", "codex", "codex-plugin", "grok", "macos"}
def result(value, expected):
    return "BLOCKED" if value is None else "PASS" if value == expected else "FAIL"
branch = data.get("defaultBranchRef")
license_info = data.get("licenseInfo")
observed_topics = data.get("repositoryTopics")
values = {
    "visibility": result(data.get("visibility"), "PRIVATE"),
    "default_branch": result(branch.get("name") if isinstance(branch, dict) else None, "main"),
    "license_detection": result(license_info.get("spdxId") if isinstance(license_info, dict) else None, "MIT"),
    "description": result(data.get("description"), description),
    "topics": result({str(item).lower() for item in observed_topics} if isinstance(observed_topics, list) else None, topics),
}
Path(sys.argv[2]).write_text("".join(f"{key}:{value}\n" for key, value in values.items()), encoding="utf-8")
PY
then
  while IFS=: read -r key value; do record_state "$key" "$value"; done < "$RUN_ROOT/public-repo-metadata-state.tsv"
else
  record_state visibility BLOCKED
  record_state default_branch BLOCKED
  record_state license_detection BLOCKED
  record_state description BLOCKED
  record_state topics BLOCKED
fi
```

PASS requires exact PRIVATE visibility, main, MIT, the approved description, and the case-insensitive topic set. Missing external fields are BLOCKED; observed mismatches are FAIL. No metadata mutation is authorized.

- [ ] **Step 7: Verify the exact final document-review round.** Read only the pointer written by Task 3; never glob historical runs. Validate the exact eight current documents, input hashes/modes, eight Sol High reports, one Sol xhigh report, schema, and zero Critical/Important findings. Missing, stale, duplicated, or malformed inputs are BLOCKED; a nonzero finding count is FAIL. Task 4 must not dispatch a second unchanged round.

```bash
FINAL_REVIEW_ROOT_FILE="$RUN_ROOT/public-readiness-final-doc-review-root.txt"
DOC_REVIEW_RC=2
if POINTER_MODE=$(stat -f '%Lp' "$FINAL_REVIEW_ROOT_FILE" 2>/dev/null) && test "$POINTER_MODE" = 600; then
  FINAL_ROOT=$(cat "$FINAL_REVIEW_ROOT_FILE")
  if test "$FINAL_ROOT" = "$(cd "$FINAL_ROOT" 2>/dev/null && pwd -P)"; then case "$FINAL_ROOT" in "$RUN_ROOT"/public-doc-review-final-final-attempt.*) python3 "$REPO_ROOT/.github/scripts/validate_doc_review.py" "$FINAL_ROOT" final "$REPO_ROOT" && DOC_REVIEW_RC=0 || DOC_REVIEW_RC=$? ;; esac; fi
fi
if test "$DOC_REVIEW_RC" -eq 0; then record_state document_review PASS
elif test "$DOC_REVIEW_RC" -eq 1; then record_state document_review FAIL
else record_state document_review BLOCKED
fi
```

- [ ] **Step 8: Obtain one independent implementation review and enforce the no-live boundary.** Use deterministic `$RUN_ROOT/public-readiness-review-$EVIDENCE_SHA`; never use it as a bridge worktree root. Bind all inputs to BASE_SHA/EVIDENCE_SHA. Missing, equal/non-ancestor revisions, empty diff, or missing input is BLOCKED.

```bash
REVIEW_ROOT="$RUN_ROOT/public-readiness-review-$EVIDENCE_SHA"
REVIEW_FILE="$REVIEW_ROOT/sol-high-implementation.md"
REVIEW_READY=0
if test "$REVISION_OK" -eq 1 && test "$DOC_REVIEW_RC" -eq 0 && mkdir "$REVIEW_ROOT"; then
  chmod 700 "$REVIEW_ROOT"
  if (
    git diff --no-ext-diff --binary --full-index --unified=80 "$BASE_SHA" "$EVIDENCE_SHA" -- . > "$REVIEW_ROOT/implementation.diff"
    git diff --no-ext-diff --unified=0 "$BASE_SHA" "$EVIDENCE_SHA" -- . > "$REVIEW_ROOT/implementation.zero.diff"
    test -s "$REVIEW_ROOT/implementation.diff"
    git diff --no-ext-diff --name-status "$BASE_SHA" "$EVIDENCE_SHA" -- . > "$REVIEW_ROOT/implementation.name-status"
    git diff --no-ext-diff --summary "$BASE_SHA" "$EVIDENCE_SHA" -- . > "$REVIEW_ROOT/implementation.modes"
    git log --format='%H %s' "$BASE_SHA..$EVIDENCE_SHA" > "$REVIEW_ROOT/implementation.commits"
    printf 'base_sha: %s\nevidence_sha: %s\n' "$BASE_SHA" "$EVIDENCE_SHA" > "$REVIEW_ROOT/revisions.txt"
    cp -p "$RUN_ROOT/public-readiness-final-doc-review-root.txt" "$REVIEW_ROOT/final-review-pointer.txt"
    cp -p "$FINAL_ROOT/input-manifest.tsv" "$REVIEW_ROOT/final-input-manifest.tsv"
    mkdir -p "$REVIEW_ROOT/current-inputs" "$REVIEW_ROOT/final-reports"
    for input in AGENTS.md README.md CONTRIBUTING.md SECURITY.md LICENSE docs/superpowers/specs/2026-07-11-public-release-readiness-design.md \
      docs/superpowers/specs/2026-07-11-grokbuild-acp-bridge-design.md docs/superpowers/plans/2026-07-11-grokbuild-acp-bridge.md \
      docs/superpowers/plans/2026-07-12-public-release-readiness.md plugins/grokbuild-subagent/README.md plugins/grokbuild-subagent/.mcp.json plugins/grokbuild-subagent/.codex-plugin/plugin.json \
      plugins/grokbuild-subagent/bridge/acp.py plugins/grokbuild-subagent/bridge/contracts.py plugins/grokbuild-subagent/bridge/runner.py plugins/grokbuild-subagent/bridge/sandbox_pid.py \
      plugins/grokbuild-subagent/bridge/server.py plugins/grokbuild-subagent/scripts/launch_server.sh plugins/grokbuild-subagent/scripts/check_plugin_policy.py .github/scripts/validate_doc_review.py .github/scripts/validate_plugin.py \
      .github/workflows/macos.yml; do
      mkdir -p "$REVIEW_ROOT/current-inputs/$(dirname "$input")"
      cp -p "$input" "$REVIEW_ROOT/current-inputs/$input"
    done
    for report in round-final-sol-high-AGENTS.md round-final-sol-high-acp-design.md round-final-sol-high-acp-plan.md round-final-sol-high-plugin-readme.md round-final-sol-high-root-readme.md round-final-sol-high-contributing.md \
      round-final-sol-high-security.md round-final-sol-high-license.md round-final-sol-xhigh-interdoc.md; do
      cp -p "$FINAL_ROOT/$report" "$REVIEW_ROOT/final-reports/$report"
    done
    printf '%s\n' 'Inspect target.txt and verify.py. Do not modify anything. Return structured ACP completion.' > "$REVIEW_ROOT/native-review-prompt.md"
    printf '%s\n' 'Inspect target.txt and verify.py. Use shell to change only the first line of target.txt to VALUE=after. Run /opt/homebrew/bin/python3 /Users/andrewgordon/Projects/grokbuild-acp-live-linked/verify.py. Return the result through structured ACP completion; do not emit a prose schema.' > "$REVIEW_ROOT/native-task-prompt.md"
    chmod 600 "$REVIEW_ROOT"/*-prompt.md
    python3 - "$REVIEW_ROOT" <<'PY'
import hashlib
import stat
import sys
from pathlib import Path
root = Path(sys.argv[1])
fixed = "implementation.diff implementation.zero.diff implementation.name-status implementation.modes implementation.commits revisions.txt final-review-pointer.txt final-input-manifest.tsv native-review-prompt.md native-task-prompt.md".split()
paths = [root / name for name in fixed] + sorted((root / "current-inputs").rglob("*")) + sorted((root / "final-reports").rglob("*"))
files = [path for path in paths if path.is_file()]
text = "".join(f"{path.relative_to(root).as_posix()}\t{hashlib.sha256(path.read_bytes()).hexdigest()}\t{stat.S_IMODE(path.stat().st_mode):04o}\n" for path in files)
(root / "review-input-manifest.tsv").write_text(text, encoding="utf-8")
(root / "review-input-manifest.tsv").chmod(0o600)
PY
  ); then
    REVIEW_READY=1
  else
    record_state implementation_review BLOCKED
    record_state native_decision BLOCKED
    record_state native_acceptance BLOCKED
  fi
else
  record_state implementation_review BLOCKED
  record_state native_decision BLOCKED
  record_state native_acceptance BLOCKED
fi
```

Dispatch one fresh Sol High with every manifested input. It writes only `$REVIEW_FILE`, mode `0600`, using this variable-valued exact prefix:

```text
VERDICT: READY|NOT_READY
CRITICAL: <integer>
IMPORTANT: <integer>
MINOR: <integer>
INPUTS_COMPLETE: YES|NO
BASE_SHA: <40-lowercase-hex>
EVIDENCE_SHA: <40-lowercase-hex>
INPUT_MANIFEST_SHA256: <64-lowercase-hex>
RUNTIME_SEMANTIC_CHANGE: YES|NO
PORTABILITY_ONLY: YES|NO
SEMANTIC_CATEGORIES: NONE|<comma-separated unique category enums>
NATIVE_DECISION: ALLOWED|NOT_RUN|BLOCKED
```

`ALLOWED` appends exactly `SEMANTIC_TRIGGER: <category>|<changed-runtime-path>|<changed-line>`, `RATIONALE: <text>`, `BOUNDED_SCOPE: <text>`, and `NATIVE_CALL: <one JSON object>`. Other decisions append none. Every finding is `FINDING: severity=CRITICAL|IMPORTANT|MINOR path=<diff-path> line=<changed-line> contract=<token> remediation=<text> semantic_change=YES|NO semantic_category=NONE|<category-enum>`; `NONE` is required iff `semantic_change=NO`. The parser derives the runtime flag, category set, trigger, decision, and exact call from those findings. Missing or contradictory data is BLOCKED; a portability-only review with no semantic finding is necessarily `NOT_RUN` with no call fields or attempt.

For `ALLOWED`, the reviewer chooses exactly one of these shapes, substituting the actual absolute `$REVIEW_ROOT` only in `prompt_ref`:

```json
{"tool":"grok_review","mode":"review","canonical_root":"/Users/andrewgordon/Projects/grokbuild-acp-live-primary","prompt_ref":"<REVIEW_ROOT>/native-review-prompt.md","expected_result_fields":["outcome","code","result.stop_reason","result.final_message","result.event_summaries","result.changed_files","artifacts"],"expected_stop_reason":"end_turn","expected_changed_files":[],"expected_approval_prompt_count":0,"expected_approval_event_count":0}
{"tool":"grok_task","mode":"task","canonical_root":"/Users/andrewgordon/Projects/grokbuild-acp-live-linked","prompt_ref":"<REVIEW_ROOT>/native-task-prompt.md","expected_result_fields":["outcome","code","result.stop_reason","result.final_message","result.event_summaries","result.changed_files","artifacts"],"expected_stop_reason":"end_turn","expected_changed_files":[{"path":"target.txt","kind":"modified"}],"expected_approval_prompt_count":1,"expected_approval_event_count":1}
```

Save the following complete parser as `$REVIEW_ROOT/parse-review.py`, mode `0600`. It never reads `parsed-review.tsv`; every run derives and atomically replaces it:

```python
import hashlib, json, os, re, stat, subprocess, sys
from pathlib import Path
root, base, evidence, run_root, repo, phase = Path(sys.argv[1]), sys.argv[2], sys.argv[3], Path(sys.argv[4]), Path(sys.argv[5]), sys.argv[6]
out, attempt_dir = root / "parsed-review.tsv", root / "native-attempt"
def emit(a="BLOCKED", b="BLOCKED", c="BLOCKED"):
    temp = out.with_suffix(".tmp"); temp.write_text(f"implementation_review:{a}\nnative_decision:{b}\nnative_acceptance:{c}\n", encoding="utf-8"); os.chmod(temp, 0o600); os.replace(temp, out)
def fail(): raise ValueError
def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def changed_line(path, number):
    text = (root / "implementation.zero.diff").read_text(encoding="utf-8")
    match = re.search(rf"(?ms)^diff --git a/{re.escape(path)} b/{re.escape(path)}\n(.*?)(?=^diff --git |\Z)", text)
    if match is None: return False
    for item in re.finditer(r"(?m)^@@ -([0-9]+)(?:,([0-9]+))? \+([0-9]+)(?:,([0-9]+))? @@", match.group(1)):
        old, old_n, new, new_n = int(item[1]), int(item[2] or 1), int(item[3]), int(item[4] or 1)
        if old <= number < old + old_n or new <= number < new + new_n: return True
    return False
def write_exclusive(path, value):
    data = (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode(); descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600); os.fchmod(descriptor, 0o600)
    with os.fdopen(descriptor, "wb") as stream: stream.write(data); stream.flush(); os.fsync(stream.fileno())
    descriptor = os.open(path.parent, os.O_RDONLY)
    try: os.fsync(descriptor)
    finally: os.close(descriptor)
def native_result(call):
    result_path, host_path = attempt_dir / "native-result.json", attempt_dir / "native-host-observation.json"
    if not result_path.is_file() or not host_path.is_file() or stat.S_IMODE(result_path.stat().st_mode) != 0o600 or stat.S_IMODE(host_path.stat().st_mode) != 0o600: return "BLOCKED"
    try: result, host = json.loads(result_path.read_text()), json.loads(host_path.read_text())
    except (OSError, json.JSONDecodeError): return "BLOCKED"
    host_keys = {"tool", "call_count", "approval_prompt_count", "approval_event_count", "source"}
    if set(host) != host_keys or any(type(host[key]) is not int for key in ("call_count", "approval_prompt_count", "approval_event_count")) or host["tool"] != call["tool"] or host["call_count"] != 1 or host["source"] != "codex-native-tool-host": return "BLOCKED"
    approvals = host["approval_prompt_count"] == call["expected_approval_prompt_count"] and host["approval_event_count"] == call["expected_approval_event_count"]
    if set(result) != {"outcome", "code", "result", "artifacts"}: return "BLOCKED"
    failures = set("INVALID_INPUT INVALID_ROOT INVALID_WORKTREE ARTIFACT_ERROR GROK_EXEC_ERROR GROK_TIMEOUT GROK_CANCELLED GROK_EXIT_ERROR ACP_PROTOCOL_ERROR ACP_POLICY_ERROR ACP_SANDBOX_ERROR OUTPUT_OVERFLOW".split()); artifact_keys = {"run_dir", "prompt", "transcript", "stderr", "provenance", "result"}
    def safe_artifacts(value): return value is None or isinstance(value, dict) and set(value) == artifact_keys and all(Path(item).is_absolute() and run_root.resolve() in Path(item).resolve().parents for item in value.values())
    if result["outcome"] == "error": return "FAIL" if result["code"] in failures and result["result"] is None and safe_artifacts(result["artifacts"]) else "BLOCKED"
    if result["outcome"] != "ok" or result["code"] is not None or not isinstance(result["result"], dict) or result["artifacts"] is None or not safe_artifacts(result["artifacts"]): return "BLOCKED"
    completion = result["result"]; kinds, statuses = set("agent_message tool_call tool_update plan".split()), set("pending in_progress completed failed unknown".split())
    if set(completion) != {"stop_reason", "final_message", "event_summaries", "changed_files"}: return "BLOCKED"
    if not isinstance(completion["stop_reason"], str) or completion["final_message"] is not None and not isinstance(completion["final_message"], str) or not isinstance(completion["event_summaries"], list) or any(set(item) != {"kind", "status"} or item["kind"] not in kinds or item["status"] not in statuses for item in completion["event_summaries"]): return "BLOCKED"
    observed = completion["stop_reason"] == call["expected_stop_reason"] and completion["changed_files"] == call["expected_changed_files"]; return "PASS" if approvals and observed else "FAIL"
emit()
try:
    if phase not in {"preflight", "claim", "final"}: fail()
    manifest = root / "review-input-manifest.tsv"
    current = "AGENTS.md README.md CONTRIBUTING.md SECURITY.md LICENSE docs/superpowers/specs/2026-07-11-public-release-readiness-design.md docs/superpowers/specs/2026-07-11-grokbuild-acp-bridge-design.md docs/superpowers/plans/2026-07-11-grokbuild-acp-bridge.md docs/superpowers/plans/2026-07-12-public-release-readiness.md plugins/grokbuild-subagent/README.md plugins/grokbuild-subagent/.mcp.json plugins/grokbuild-subagent/.codex-plugin/plugin.json plugins/grokbuild-subagent/bridge/acp.py plugins/grokbuild-subagent/bridge/contracts.py plugins/grokbuild-subagent/bridge/runner.py plugins/grokbuild-subagent/bridge/sandbox_pid.py plugins/grokbuild-subagent/bridge/server.py plugins/grokbuild-subagent/scripts/launch_server.sh plugins/grokbuild-subagent/scripts/check_plugin_policy.py .github/scripts/validate_doc_review.py .github/scripts/validate_plugin.py .github/workflows/macos.yml".split()
    reports = "round-final-sol-high-AGENTS.md round-final-sol-high-acp-design.md round-final-sol-high-acp-plan.md round-final-sol-high-plugin-readme.md round-final-sol-high-root-readme.md round-final-sol-high-contributing.md round-final-sol-high-security.md round-final-sol-high-license.md round-final-sol-xhigh-interdoc.md".split()
    fixed = set("implementation.diff implementation.zero.diff implementation.name-status implementation.modes implementation.commits revisions.txt final-review-pointer.txt final-input-manifest.tsv native-review-prompt.md native-task-prompt.md".split()); required = fixed | {f"current-inputs/{name}" for name in current} | {f"final-reports/{name}" for name in reports}
    rows = [line.split("\t") for line in manifest.read_text(encoding="utf-8").splitlines()]
    if any(len(row) != 3 for row in rows) or len(rows) != len({row[0] for row in rows}) or {row[0] for row in rows} != required: fail()
    for name, sha, mode in rows:
        path = root / name
        if digest(path) != sha or f"{stat.S_IMODE(path.stat().st_mode):04o}" != mode: fail()
        if name.startswith("current-inputs/"):
            source = repo / name.removeprefix("current-inputs/")
            if digest(source) != sha or f"{stat.S_IMODE(source.stat().st_mode):04o}" != mode: fail()
    commands = {"implementation.diff": ["git", "-C", str(repo), "diff", "--no-ext-diff", "--binary", "--full-index", "--unified=80", base, evidence, "--", "."], "implementation.zero.diff": ["git", "-C", str(repo), "diff", "--no-ext-diff", "--unified=0", base, evidence, "--", "."], "implementation.name-status": ["git", "-C", str(repo), "diff", "--no-ext-diff", "--name-status", base, evidence, "--", "."], "implementation.modes": ["git", "-C", str(repo), "diff", "--no-ext-diff", "--summary", base, evidence, "--", "."], "implementation.commits": ["git", "-C", str(repo), "log", "--format=%H %s", f"{base}..{evidence}"]}
    if any((root / name).read_bytes() != subprocess.check_output(command) for name, command in commands.items()): fail()
    lines = (root / "sol-high-implementation.md").read_text(encoding="utf-8").splitlines()
    keys = "VERDICT CRITICAL IMPORTANT MINOR INPUTS_COMPLETE BASE_SHA EVIDENCE_SHA INPUT_MANIFEST_SHA256 RUNTIME_SEMANTIC_CHANGE PORTABILITY_ONLY SEMANTIC_CATEGORIES NATIVE_DECISION".split()
    if stat.S_IMODE(root.stat().st_mode) != 0o700 or stat.S_IMODE(manifest.stat().st_mode) != 0o600 or stat.S_IMODE((root / "sol-high-implementation.md").stat().st_mode) != 0o600 or len(lines) < len(keys) or any(not lines[i].startswith(f"{key}: ") for i, key in enumerate(keys)): fail()
    values = {key: lines[i].split(": ", 1)[1] for i, key in enumerate(keys)}; index = len(keys)
    if values["BASE_SHA"] != base or values["EVIDENCE_SHA"] != evidence or values["INPUT_MANIFEST_SHA256"] != digest(manifest): fail()
    if values["VERDICT"] not in {"READY", "NOT_READY"} or values["INPUTS_COMPLETE"] not in {"YES", "NO"}: fail()
    counts = {key: int(values[key]) for key in ("CRITICAL", "IMPORTANT", "MINOR")}; categories = values["SEMANTIC_CATEGORIES"].split(",")
    enums = set("NONE ACP APPROVAL SANDBOX CHILD_INVOCATION SCHEMA BOUNDS DEADLINES CLEANUP CAPABILITY RESULT_PROJECTION FAILURE_CODES WORKTREE".split())
    if len(categories) != len(set(categories)) or not set(categories) <= enums: fail()
    decision = values["NATIVE_DECISION"]; call = extra = None
    if values["RUNTIME_SEMANTIC_CHANGE"] not in {"YES", "NO"} or values["PORTABILITY_ONLY"] not in {"YES", "NO"} or decision not in {"ALLOWED", "NOT_RUN", "BLOCKED"}: fail()
    if decision == "ALLOWED":
        extras = "SEMANTIC_TRIGGER RATIONALE BOUNDED_SCOPE NATIVE_CALL".split()
        if len(lines) < index + 4 or any(not lines[index + i].startswith(f"{key}: ") for i, key in enumerate(extras)): fail()
        extra = {key: lines[index + i].split(": ", 1)[1] for i, key in enumerate(extras)}; index += 4; trigger = extra["SEMANTIC_TRIGGER"].split("|")
        if len(trigger) != 3 or not trigger[2].isdigit() or not extra["RATIONALE"] or not extra["BOUNDED_SCOPE"]: fail()
        call = json.loads(extra["NATIVE_CALL"])
    observed = {key: 0 for key in counts}; semantic = []
    finding = re.compile(r"FINDING: severity=(CRITICAL|IMPORTANT|MINOR) path=(\S+) line=([0-9]+) contract=\S+ remediation=.+ semantic_change=(YES|NO) semantic_category=([A-Z_]+)")
    for line in lines[index:]:
        match = finding.fullmatch(line)
        if match is None or match[5] not in enums or (match[4] == "NO") != (match[5] == "NONE") or not changed_line(match[2], int(match[3])): fail()
        observed[match[1]] += 1; semantic += [(match[5], match[2], int(match[3]))] if match[4] == "YES" else []
    if observed != counts or values["VERDICT"] == "READY" and (counts["CRITICAL"] or counts["IMPORTANT"]): fail()
    implementation = "BLOCKED" if values["INPUTS_COMPLETE"] == "NO" else "PASS" if values["VERDICT"] == "READY" else "FAIL"
    if implementation != "PASS": emit(implementation, "BLOCKED", "BLOCKED"); raise SystemExit(2 if phase == "claim" else 0)
    category_set = {item[0] for item in semantic}; top_valid = (values["RUNTIME_SEMANTIC_CHANGE"], values["PORTABILITY_ONLY"]) == (("YES", "NO") if semantic else ("NO", "YES")) and (set(categories) == category_set if semantic else categories == ["NONE"])
    derived = "ALLOWED" if semantic and top_valid else "NOT_RUN" if not semantic and top_valid else "BLOCKED"
    if decision != derived: derived = "BLOCKED"
    legacy = (root / "native-result.json", root / "native-host-observation.json")
    if any(path.exists() for path in legacy): fail()
    if derived == "NOT_RUN":
        if attempt_dir.exists() or phase == "claim": emit("PASS", "BLOCKED", "BLOCKED"); raise SystemExit(2)
        emit("PASS", "NOT_RUN", "NOT_RUN"); raise SystemExit
    if derived == "BLOCKED": emit("PASS", "BLOCKED", "BLOCKED"); raise SystemExit(2 if phase == "claim" else 0)
    semantic_paths = {"plugins/grokbuild-subagent/.mcp.json", "plugins/grokbuild-subagent/bridge/acp.py", "plugins/grokbuild-subagent/bridge/contracts.py", "plugins/grokbuild-subagent/bridge/runner.py", "plugins/grokbuild-subagent/bridge/sandbox_pid.py", "plugins/grokbuild-subagent/bridge/server.py"}
    trigger_tuple = (trigger[0], trigger[1], int(trigger[2]))
    if trigger_tuple not in semantic or trigger[1] not in semantic_paths or not changed_line(trigger[1], int(trigger[2])): fail()
    fields = ["outcome", "code", "result.stop_reason", "result.final_message", "result.event_summaries", "result.changed_files", "artifacts"]
    specs = {"review": ("grok_review", "/Users/andrewgordon/Projects/grokbuild-acp-live-primary", "native-review-prompt.md", [], 0), "task": ("grok_task", "/Users/andrewgordon/Projects/grokbuild-acp-live-linked", "native-task-prompt.md", [{"path":"target.txt","kind":"modified"}], 1)}
    if not isinstance(call, dict) or set(call) != {"tool", "mode", "canonical_root", "prompt_ref", "expected_result_fields", "expected_stop_reason", "expected_changed_files", "expected_approval_prompt_count", "expected_approval_event_count"} or call.get("mode") not in specs: fail()
    tool, canonical, prompt, changed, approvals = specs[call["mode"]]
    if (call["tool"], call["canonical_root"], call["prompt_ref"], call["expected_result_fields"], call["expected_stop_reason"], call["expected_changed_files"], call["expected_approval_prompt_count"], call["expected_approval_event_count"]) != (tool, canonical, str(root / prompt), fields, "end_turn", changed, approvals, approvals): fail()
    canonical_path = Path(canonical)
    expected_prompt = "Inspect target.txt and verify.py. Do not modify anything. Return structured ACP completion.\n" if call["mode"] == "review" else "Inspect target.txt and verify.py. Use shell to change only the first line of target.txt to VALUE=after. Run /opt/homebrew/bin/python3 /Users/andrewgordon/Projects/grokbuild-acp-live-linked/verify.py. Return the result through structured ACP completion; do not emit a prose schema.\n"
    if (root / prompt).read_text(encoding="utf-8") != expected_prompt: fail()
    if Path(subprocess.check_output(["git", "-C", canonical, "rev-parse", "--show-toplevel"], text=True).strip()).resolve() != canonical_path.resolve(): fail()
    if call["mode"] == "review" and not any((canonical_path / item.decode()).is_file() and not (canonical_path / item.decode()).is_symlink() for item in subprocess.check_output(["git", "-C", canonical, "ls-files", "-z", "--cached"]).split(b"\0") if item): fail()
    if call["mode"] == "task" and (subprocess.check_output(["git", "-C", canonical, "status", "--porcelain=v1", "-z", "--untracked-files=all"]) or subprocess.check_output(["git", "-C", canonical, "rev-parse", "--git-dir"]) == subprocess.check_output(["git", "-C", canonical, "rev-parse", "--git-common-dir"])): fail()
    attempt = {"base_sha": base, "evidence_sha": evidence, "review_input_manifest_sha256": digest(manifest), "semantic_trigger": extra["SEMANTIC_TRIGGER"], "tool": call["tool"], "mode": call["mode"], "canonical_root": call["canonical_root"], "prompt_sha256": digest(root / prompt), "native_call_sha256": hashlib.sha256(extra["NATIVE_CALL"].encode()).hexdigest()}
    if phase == "preflight":
        if attempt_dir.exists(): emit("PASS", "ALLOWED", "BLOCKED"); raise SystemExit(2)
        emit("PASS", "ALLOWED", "BLOCKED"); raise SystemExit
    if phase == "claim":
        try: os.mkdir(attempt_dir, 0o700)
        except FileExistsError: emit("PASS", "ALLOWED", "BLOCKED"); raise SystemExit(2)
        os.chmod(attempt_dir, 0o700); descriptor = os.open(root, os.O_RDONLY)
        try: os.fsync(descriptor)
        finally: os.close(descriptor)
        write_exclusive(attempt_dir / "native-attempt.json", attempt); emit("PASS", "ALLOWED", "BLOCKED"); raise SystemExit
    attempt_path = attempt_dir / "native-attempt.json"
    if stat.S_IMODE(attempt_dir.stat().st_mode) != 0o700 or stat.S_IMODE(attempt_path.stat().st_mode) != 0o600 or json.loads(attempt_path.read_text()) != attempt: fail()
    emit("PASS", "ALLOWED", native_result(call))
except SystemExit: raise
except (OSError, UnicodeError, ValueError, TypeError, KeyError, json.JSONDecodeError, subprocess.SubprocessError): emit(); raise SystemExit(2)
```

Run `python3 "$REVIEW_ROOT/parse-review.py" "$REVIEW_ROOT" "$BASE_SHA" "$EVIDENCE_SHA" "$RUN_ROOT" "$REPO_ROOT" preflight`. Exact `PASS/ALLOWED/BLOCKED` and exit zero permit only an immediate `claim` run of the same command. `claim` revalidates every precondition, then atomically creates mode-0700 `native-attempt/` and exclusively creates/fsyncs mode-0600 `native-attempt.json`, binding both SHAs, the review-input-manifest digest, semantic trigger, tool/mode/canonical root, prompt digest, and exact `NATIVE_CALL` digest. Only the process whose `claim` run exits zero may invoke the selected native Codex MCP tool—not direct JSON-RPC—with exactly `{"root": canonical_root, "prompt": prompt_ref contents}`. An existing or partial claim is permanent BLOCKED evidence: never delete, rename, overwrite, repair, or retry it. The task fixture's dirty status is checked before claim and must remain dirty; never reset, restore, stash, or repair it.

After that one invocation, exclusively create with `O_CREAT|O_EXCL`, mode `0600`, file fsync, and directory fsync only `native-attempt/native-result.json` containing returned `structuredContent` and `native-attempt/native-host-observation.json` containing exactly `tool`, `call_count:1`, `approval_prompt_count`, `approval_event_count`, and `source:"codex-native-tool-host"`. Never infer approvals from child flags or ACP frames. Run the parser with `final`; `outcome:"ok"`, retained mode-specific fields, and host counts must match for PASS. A well-formed error/mismatch is FAIL; any missing, malformed, ambiguous, crash, or persistence failure is BLOCKED with no retry. `NOT_RUN` requires no claim and makes zero calls.

```bash
if test "$REVIEW_READY" -eq 1 && test "$(wc -l < "$REVIEW_ROOT/parsed-review.tsv")" -eq 3; then
  while IFS=: read -r key value; do record_state "$key" "$value"; done < "$REVIEW_ROOT/parsed-review.tsv"
elif test "$REVIEW_READY" -eq 1; then
  record_state implementation_review BLOCKED
  record_state native_decision BLOCKED
  record_state native_acceptance BLOCKED
fi
```

- [ ] **Step 9: Write one private readiness report and stop at the publication boundary.** Parse the state file as one complete object. Required keys are revision_integrity, focused_local, active_paths, historical_docs, secret_scan_tree, secret_scan_history, remote_default_branch, remote_head, remote_workflow, remote_ci, fresh_clone_validation, source_cache_identity, cleanup, visibility, license_detection, default_branch, description, topics, document_review, implementation_review, native_decision, and native_acceptance. Reject missing, extra, duplicate, undefined, or invalid values. Require native_decision NOT_RUN iff native_acceptance NOT_RUN; ALLOWED requires PASS/FAIL/BLOCKED acceptance; BLOCKED requires BLOCKED acceptance.

```bash
REPORT="$RUN_ROOT/public-readiness-$EVIDENCE_SHA.md"
if python3 - "$STATE_FILE" "$REPORT" "$EVIDENCE_SHA" "$BASE_SHA" <<'PY'
import json
import os
import sys
from pathlib import Path
state_path, report, evidence, base = map(Path, sys.argv[1:])
required = {
    "revision_integrity", "focused_local", "active_paths", "historical_docs", "secret_scan_tree", "secret_scan_history",
    "remote_default_branch", "remote_head", "remote_workflow", "remote_ci", "fresh_clone_validation",
    "source_cache_identity", "cleanup", "visibility", "license_detection", "default_branch", "description", "topics",
    "document_review", "implementation_review", "native_decision", "native_acceptance",
}
state = json.loads(state_path.read_text(encoding="utf-8"))
if set(state) != required: raise SystemExit("state set is incomplete or has extras")
for key, value in state.items():
    allowed = {"ALLOWED", "NOT_RUN", "BLOCKED"} if key == "native_decision" else {"PASS", "FAIL", "BLOCKED", "NOT_RUN"}
    if value not in allowed: raise SystemExit("invalid state")
if state["native_decision"] == "NOT_RUN" and state["native_acceptance"] != "NOT_RUN": raise SystemExit("native NOT_RUN mismatch")
if state["native_decision"] == "ALLOWED" and state["native_acceptance"] not in {"PASS", "FAIL", "BLOCKED"}: raise SystemExit("native ALLOWED mismatch")
if state["native_decision"] == "BLOCKED" and state["native_acceptance"] != "BLOCKED": raise SystemExit("native BLOCKED mismatch")
if any(value == "NOT_RUN" for key, value in state.items() if key not in {"native_decision", "native_acceptance"}): raise SystemExit("non-native NOT_RUN")
status = "FAIL" if any(value == "FAIL" for value in state.values()) else "BLOCKED" if any(value == "BLOCKED" for value in state.values()) else "READY"
lines = ["# GrokBuild public-readiness evidence", "", f"evidence_sha: {evidence}", f"base_sha: {base}", f"status: {status}"]
lines.extend(f"{key}: {state[key]}" for key in sorted(state))
lines.extend(("publication_state: unchanged", "visibility_release_publication: unchanged; separate explicit user approval required"))
temporary = report.with_suffix(".tmp")
temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
os.chmod(temporary, 0o600)
os.replace(temporary, report)
PY
then
  :
else
  printf '%s\n' '# GrokBuild public-readiness evidence' '' "evidence_sha: $EVIDENCE_SHA" "base_sha: $BASE_SHA" 'status: BLOCKED' 'publication_state: unchanged' 'visibility_release_publication: unchanged; separate explicit user approval required' > "$REPORT"
  chmod 600 "$REPORT"
fi
```

Derivation is explicit: any FAIL yields FAIL; otherwise any BLOCKED yields BLOCKED; otherwise READY. READY is written only when every non-native state is PASS and native fields are coherent. The report contains no raw output, prompts, secrets, frames, session IDs, approval schemas, or environment values; visibility, release, and publication remain unchanged.

The six tasks cover the full bounded readiness evidence chain. External conditions remain: an authorized operator must produce remote CI; `gitleaks`, isolated Codex install/cache evidence, and GitHub metadata must be available; native Grok remains unauthorized without the derived semantic trigger, exact prescribed call, and durable claim. None authorizes ACP, visibility, release, or publication changes.
