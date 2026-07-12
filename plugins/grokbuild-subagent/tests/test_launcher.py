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
