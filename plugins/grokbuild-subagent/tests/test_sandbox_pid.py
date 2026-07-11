"""Focused canonical-root, Git-bound, and PID sandbox-probe tests."""

from __future__ import annotations

import importlib
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock


def _load_sandbox() -> Any:
    try:
        return importlib.import_module("bridge.sandbox_pid")
    except (ImportError, ModuleNotFoundError):
        return None


class SandboxPidTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sandbox = _load_sandbox()

    def setUp(self) -> None:
        self.assertIsNotNone(self.sandbox, "bridge.sandbox_pid is missing")
        self.tmp = Path(tempfile.mkdtemp(prefix="sandbox-test-", dir="/private/tmp"))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.run_git("init", "-q")
        self.run_git("config", "user.email", "sandbox@example.invalid")
        self.run_git("config", "user.name", "Sandbox Tests")
        (self.repo / "z.txt").write_text("z\n", encoding="utf-8")
        (self.repo / "a.txt").write_text("a\n", encoding="utf-8")
        (self.repo / "ignored-dir").mkdir()
        self.run_git("add", "a.txt", "z.txt")
        self.run_git("commit", "-qm", "seed")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_git(self, *args: str) -> None:
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def test_root_and_probe_selection_are_canonical_and_raw_byte_sorted(self) -> None:
        root = self.sandbox.validate_git_root(self.repo)
        self.assertEqual(root, self.repo.resolve())
        probe = self.sandbox.select_probe_file(root)
        self.assertEqual(probe, (root / "a.txt").resolve())
        self.assertTrue(stat.S_ISREG(probe.stat().st_mode))

    def test_validate_git_root_routes_through_bounded_helper(self) -> None:
        root = self.repo.resolve()
        with mock.patch.object(
            self.sandbox,
            "_run_bounded_git",
            return_value=(os.fsencode(str(root)) + b"\n"),
        ) as bounded:
            self.assertEqual(self.sandbox.validate_git_root(root), root)
        bounded.assert_called_once_with(root, "rev-parse", "--show-toplevel", max_bytes=self.sandbox.MAX_GIT_STATUS_BYTES)

    def test_invalid_non_git_subdirectory_empty_and_no_regular_probe_roots(self) -> None:
        for candidate in (self.tmp / "missing", self.tmp / "plain"):
            if candidate.name == "plain":
                candidate.mkdir()
            with self.assertRaises(self.sandbox.SandboxError) as raised:
                self.sandbox.validate_git_root(candidate)
            self.assertEqual(raised.exception.code, "INVALID_ROOT")
        with self.assertRaises(self.sandbox.SandboxError) as raised:
            self.sandbox.validate_git_root(self.repo / "ignored-dir")
        self.assertEqual(raised.exception.code, "INVALID_ROOT")

        empty = self.tmp / "empty"
        empty.mkdir()
        subprocess.run(["git", "-C", str(empty), "init", "-q"], check=True)
        with self.assertRaises(self.sandbox.SandboxError) as raised:
            self.sandbox.select_probe_file(empty)
        self.assertEqual(raised.exception.code, "INVALID_ROOT")

    def test_three_checks_bind_one_live_pid_and_four_filesystem_predicates(self) -> None:
        calls: list[tuple[int, str, str]] = []

        def sandbox_check(pid: int, operation: str, path: str) -> int:
            calls.append((pid, operation, path))
            return 0 if operation == "file-read*" else 1

        probe = self.sandbox.SandboxProbe(
            sandbox_check=sandbox_check,
            identity=lambda pid: (pid, os.getpgid(pid)),
        )
        root = self.repo.resolve()
        existing = (root / "a.txt").resolve()
        process = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        lifecycle = self.sandbox.SandboxLifecycle(
            probe,
            pid=process.pid,
            root=root,
            existing_file=existing,
        )
        acp = importlib.import_module("bridge.acp")

        class Transport(acp.ACPTransport):
            def __init__(self) -> None:
                self.sent: list[dict[str, object]] = []
                self.responses = iter(
                    [
                        {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1}},
                        {"jsonrpc": "2.0", "id": 2, "result": {"sessionId": "session-1"}},
                        {"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}},
                    ]
                )

            def send(self, message: dict[str, object]) -> None:
                self.sent.append(message)

            def receive(self, deadline: float) -> dict[str, object]:
                return next(self.responses)

        try:
            result = acp.ACPClient(
                transport=Transport(),
                process=process,
                root=root,
                sandbox_lifecycle=lifecycle,
                deadline=time.monotonic() + 5,
            ).run("inspect target")
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
            for stream in (process.stdin, process.stdout, process.stderr):
                if stream is not None:
                    stream.close()
        self.assertEqual(result.stop_reason, "end_turn")
        self.assertEqual(lifecycle.stage_history, ["after_spawn", "after_session_new", "before_prompt"])
        self.assertEqual(lifecycle.checkpoints, 3)
        with self.assertRaises(self.sandbox.SandboxError) as raised:
            lifecycle.before_prompt()
        self.assertEqual(raised.exception.code, "ACP_SANDBOX_ERROR")
        self.assertEqual(len(calls), 12)
        self.assertEqual({call[0] for call in calls}, {process.pid})
        self.assertEqual(
            [operation for _, operation, _ in calls[:4]],
            ["file-read*", "file-read*", "file-write*", "file-write*"],
        )

    def test_probe_rejects_identity_change_and_failed_predicate(self) -> None:
        identities = iter([("pid", 1), ("pid", 2)])
        probe = self.sandbox.SandboxProbe(
            sandbox_check=lambda pid, operation, path: 0 if operation == "file-read*" else 1,
            identity=lambda pid: next(identities),
        )
        probe.check(os.getpid(), self.repo, self.repo / "a.txt")
        with self.assertRaises(self.sandbox.SandboxError) as raised:
            probe.check(os.getpid(), self.repo, self.repo / "a.txt")
        self.assertEqual(raised.exception.code, "ACP_SANDBOX_ERROR")

    def test_probe_rejects_missing_spi_invalid_return_and_fail_open_warning(self) -> None:
        with self.assertRaises(self.sandbox.SandboxError) as raised:
            self.sandbox.SandboxProbe().check(os.getpid(), self.repo, self.repo / "a.txt")
        self.assertEqual(raised.exception.code, "ACP_SANDBOX_ERROR")
        invalid = self.sandbox.SandboxProbe(
            sandbox_check=lambda pid, operation, path: None,
            identity=lambda pid: (pid, "same-process"),
        )
        with self.assertRaises(self.sandbox.SandboxError) as raised:
            invalid.check(os.getpid(), self.repo, self.repo / "a.txt")
        self.assertEqual(raised.exception.code, "ACP_SANDBOX_ERROR")
        with self.assertRaises(self.sandbox.SandboxError) as raised:
            self.sandbox.reject_fail_open_warning(
                b"Sandbox could not be applied, continuing without sandbox"
            )
        self.assertEqual(raised.exception.code, "ACP_SANDBOX_ERROR")

    def test_probe_rejects_symlink_probe_and_dead_child(self) -> None:
        link = self.repo / "probe-link"
        link.symlink_to(self.repo / "a.txt")
        probe = self.sandbox.SandboxProbe(
            sandbox_check=lambda pid, operation, path: 0 if operation == "file-read*" else 1,
            identity=lambda pid: (pid, "same-process"),
        )
        with self.assertRaises(self.sandbox.SandboxError) as raised:
            probe.check(os.getpid(), self.repo, link)
        self.assertEqual(raised.exception.code, "ACP_SANDBOX_ERROR")
        dead = self.sandbox.SandboxProbe(
            sandbox_check=lambda pid, operation, path: 0,
            identity=lambda pid: None,
        )
        with self.assertRaises(self.sandbox.SandboxError) as raised:
            dead.check(os.getpid(), self.repo, self.repo / "a.txt")
        self.assertEqual(raised.exception.code, "ACP_SANDBOX_ERROR")

    def test_git_inventory_and_status_bounds_are_exact_and_overflow_typed(self) -> None:
        self.assertEqual(self.sandbox.MAX_GIT_INVENTORY_BYTES, 4_194_304)
        self.assertEqual(self.sandbox.MAX_GIT_STATUS_BYTES, 4_194_304)
        exact = b"x" * self.sandbox.MAX_GIT_INVENTORY_BYTES
        with mock.patch.object(self.sandbox, "_run_bounded_git", return_value=exact):
            self.assertEqual(self.sandbox.git_inventory(self.repo), exact)
        over = b"x" * (self.sandbox.MAX_GIT_STATUS_BYTES + 1)
        with mock.patch.object(self.sandbox, "_run_bounded_git", side_effect=self.sandbox.SandboxError("OUTPUT_OVERFLOW")):
            with self.assertRaises(self.sandbox.SandboxError) as raised:
                self.sandbox.git_status(self.repo)
            self.assertEqual(raised.exception.code, "OUTPUT_OVERFLOW")

    def test_git_inventory_and_status_real_cap_plus_one_reap_and_discard(self) -> None:
        fake_git = self.tmp / "git"
        pid_file = self.tmp / "git.pid"
        fake_git.write_text(
            "#!/bin/sh\n"
            "echo $$ > \"$FAKE_GIT_PID\"\n"
            "head -c \"$FAKE_GIT_BYTES\" /dev/zero\n"
            "if [ \"$FAKE_GIT_BYTES\" -gt 32 ]; then sleep 60; fi\n",
            encoding="utf-8",
        )
        fake_git.chmod(0o755)
        env = {
            "PATH": f"{self.tmp}:{os.environ['PATH']}",
            "FAKE_GIT_PID": str(pid_file),
        }
        with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(
            self.sandbox, "MAX_GIT_INVENTORY_BYTES", 32
        ), mock.patch.object(self.sandbox, "MAX_GIT_STATUS_BYTES", 32):
            os.environ["FAKE_GIT_BYTES"] = "32"
            self.assertEqual(len(self.sandbox.git_inventory(self.repo)), 32)
            os.environ["FAKE_GIT_BYTES"] = "33"
            with self.assertRaises(self.sandbox.SandboxError) as raised:
                self.sandbox.git_inventory(self.repo)
            self.assertEqual(raised.exception.code, "OUTPUT_OVERFLOW")
            overflow_pid = int(pid_file.read_text(encoding="utf-8"))
            with self.assertRaises(OSError):
                os.kill(overflow_pid, 0)
            os.environ["FAKE_GIT_BYTES"] = "32"
            self.assertEqual(len(self.sandbox.git_status(self.repo)), 32)
            os.environ["FAKE_GIT_BYTES"] = "33"
            with self.assertRaises(self.sandbox.SandboxError) as raised:
                self.sandbox.git_status(self.repo)
            self.assertEqual(raised.exception.code, "OUTPUT_OVERFLOW")


if __name__ == "__main__":
    unittest.main()
