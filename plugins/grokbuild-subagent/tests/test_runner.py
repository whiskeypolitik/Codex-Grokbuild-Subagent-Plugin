"""Gate 2 ACP-only runner tests."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from bridge import runner


FAKE_ACP = Path(__file__).parent / "fixtures" / "fake_grok_acp.py"


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", os.fspath(root), *args], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Probe:
    def __init__(self) -> None:
        self.calls: list[tuple[int, str, str]] = []

    def check(self, pid: int, root: Path, existing_file: Path) -> None:
        os.kill(pid, 0)
        self.calls.append((pid, os.fspath(root), os.fspath(existing_file)))


class RunnerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="grokbuild-runner-root-", dir="/private/tmp"))
        self.home = Path(tempfile.mkdtemp(prefix="grokbuild-runner-home-", dir="/private/tmp"))
        git(self.root, "init", "-q")
        git(self.root, "config", "user.email", "runner@example.invalid")
        git(self.root, "config", "user.name", "Runner")
        (self.root / "target.txt").write_text("before\n", encoding="utf-8")
        git(self.root, "add", "target.txt")
        git(self.root, "commit", "-qm", "seed")
        self.linked = self.root.parent / f"{self.root.name}-linked"
        git(self.root, "worktree", "add", "--detach", "-q", os.fspath(self.linked), "HEAD")

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.linked, ignore_errors=True)
        shutil.rmtree(self.home, ignore_errors=True)

    def run_fake(self, mode: str = "success", *, root: Path | None = None, probe: Probe | None = None, token: runner.CancellationToken | None = None) -> dict[str, object]:
        probe = probe or Probe()
        frames = self.home / f"{mode}.ndjson"
        descendant = self.home / f"{mode}.pid"
        command = [sys.executable, os.fspath(FAKE_ACP), "agent", "--no-leader", "--always-approve", "stdio"]
        environment = {"HOME": os.fspath(self.home), "FAKE_ACP_MODE": mode, "FAKE_ACP_FRAMES": os.fspath(frames), "FAKE_ACP_DESCENDANT_PID": os.fspath(descendant)}
        with mock.patch.object(runner, "ACP_COMMAND", command), mock.patch.object(runner, "GROK_BIN", Path(os.sys.executable)), mock.patch.object(runner, "_new_probe", return_value=probe), mock.patch.dict(os.environ, environment, clear=False):
            result = runner.execute("review", {"root": os.fspath(root or self.root), "prompt": "Inspect target."}, token)
        if descendant.exists():
            pid = int(descendant.read_text(encoding="ascii"))
            with self.subTest(mode=mode):
                self.assertTrue(self.pid_dead(pid), f"descendant {pid} survived cleanup")
        return result

    @staticmethod
    def pid_dead(pid: int) -> bool:
        try:
            os.kill(pid, 0)
        except (OSError, ProcessLookupError):
            return True
        return False

    def test_exact_acp_command_and_no_old_argv(self) -> None:
        self.assertEqual(runner.ACP_COMMAND, ["/Users/andrewgordon/.grok/bin/grok", "agent", "--no-leader", "--always-approve", "stdio"])
        self.assertNotIn("--prompt-file", runner.ACP_COMMAND)
        self.assertNotIn("--output-format", runner.ACP_COMMAND)

    def test_review_root_is_canonical_git_top_and_selects_probe(self) -> None:
        self.assertEqual(runner.validate_review_root(self.root), self.root.resolve())
        nested = self.root / "nested"
        nested.mkdir()
        with self.assertRaises(runner.BridgeFailure) as raised:
            runner.validate_review_root(nested)
        self.assertEqual(raised.exception.code, "INVALID_ROOT")
        with self.assertRaises(runner.BridgeFailure) as raised:
            runner.validate_review_root(self.home)
        self.assertEqual(raised.exception.code, "INVALID_ROOT")

    def test_review_success_projects_safe_acp_result_and_runs_three_checks(self) -> None:
        probe = Probe()
        result = self.run_fake(probe=probe)
        self.assertEqual(result["outcome"], "ok")
        self.assertEqual(result["code"], None)
        self.assertEqual(result["result"]["stop_reason"], "end_turn")
        self.assertEqual(result["result"]["final_message"], "done")
        self.assertEqual(result["result"]["changed_files"], [])
        self.assertEqual(len(probe.calls), 3)
        self.assertEqual(len({call[0] for call in probe.calls}), 1)
        self.assertNotIn("private", json.dumps(result["result"]))
        for path in result["artifacts"].values():
            self.assertTrue(str(path).startswith(os.fspath(self.home)))

    def test_review_status_mutation_is_secondary_sandbox_failure(self) -> None:
        probe = Probe()
        original = runner._status_bytes
        calls = 0

        def mutate(root: Path) -> bytes:
            nonlocal calls
            calls += 1
            return original(root) if calls == 1 else b" M target.txt\x00"

        with mock.patch.object(runner, "_status_bytes", side_effect=mutate):
            result = self.run_fake(probe=probe)
        self.assertEqual(result["code"], "ACP_SANDBOX_ERROR")
        self.assertEqual(calls, 2)

    def test_task_requires_clean_linked_worktree_and_derives_status(self) -> None:
        self.assertEqual(runner.validate_linked_worktree(self.linked), self.linked.resolve())
        (self.linked / "target.txt").write_text("dirty\n", encoding="utf-8")
        with self.assertRaises(runner.BridgeFailure) as raised:
            runner.validate_linked_worktree(self.linked)
        self.assertEqual(raised.exception.code, "INVALID_WORKTREE")

    def test_changed_status_parser_returns_safe_kinds_and_rename_destination_only(self) -> None:
        raw = b" M target.txt\x00?? new.txt\x00R  old.txt\x00new-name.txt\x00D  gone.txt\x00"
        changed = runner._changed_files(raw)
        self.assertEqual([(item.path, item.kind) for item in changed], [("target.txt", "modified"), ("new.txt", "untracked"), ("new-name.txt", "renamed"), ("gone.txt", "deleted")])

    def test_cancellation_returns_typed_failure_and_reaps(self) -> None:
        token = runner.CancellationToken()
        holder: dict[str, object] = {}

        def call() -> None:
            holder["result"] = self.run_fake("timeout", token=token)

        thread = threading.Thread(target=call)
        with mock.patch("bridge.acp.PROTOCOL_GRACE_SECONDS", 0.1):
            thread.start()
            time.sleep(0.15)
            token.cancel()
            thread.join(5.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(holder["result"]["code"], "GROK_CANCELLED")

    def test_pre_run_invalid_input_has_no_artifacts(self) -> None:
        result = runner.execute("review", {"root": "", "prompt": "Inspect."})
        self.assertEqual(result, {"outcome": "error", "code": "INVALID_INPUT", "result": None, "artifacts": None})

    def test_child_environment_overlay_is_mode_specific(self) -> None:
        with mock.patch.dict(os.environ, {"GROK_SANDBOX": "inherited", "KEEP": "yes"}, clear=False):
            review = runner._child_environment("review")
            task = runner._child_environment("task")
        self.assertEqual(review["GROK_SANDBOX"], "read-only")
        self.assertNotIn("GROK_SANDBOX", task)
        self.assertEqual(review["GROKBUILD_SUBAGENT_CHILD"], "1")
        self.assertEqual(task["KEEP"], "yes")

    def test_artifact_names_and_modes_are_private(self) -> None:
        with mock.patch.dict(os.environ, {"HOME": os.fspath(self.home)}, clear=False):
            run_dir = runner.create_run()
        paths = runner._artifact_paths(run_dir)
        self.assertEqual(set(paths) - {"run_dir"}, {"prompt", "transcript", "stderr", "provenance", "result"})
        self.assertEqual(run_dir.stat().st_mode & 0o777, 0o700)

    def test_changed_status_projection_bound_is_typed_overflow(self) -> None:
        raw = b"".join(f"?? file-{index}\x00".encode() for index in range(1025))
        with self.assertRaises(runner.BridgeFailure) as raised:
            runner._changed_files(raw)
        self.assertEqual(raised.exception.code, "OUTPUT_OVERFLOW")

    def test_task_child_environment_removes_inherited_sandbox(self) -> None:
        env_file = self.home / "task.env.json"
        command = [sys.executable, os.fspath(FAKE_ACP), "agent", "--no-leader", "--always-approve", "stdio"]
        with mock.patch.object(runner, "ACP_COMMAND", command), mock.patch.object(runner, "GROK_BIN", Path(sys.executable)), mock.patch.dict(os.environ, {"HOME": os.fspath(self.home), "GROK_SANDBOX": "inherited", "FAKE_ACP_MODE": "success", "FAKE_ACP_ENVIRONMENT": os.fspath(env_file)}, clear=False):
            result = runner.execute("task", {"root": os.fspath(self.linked), "prompt": "Inspect."})
        self.assertEqual(result["outcome"], "ok")
        observed = json.loads(env_file.read_text(encoding="utf-8"))
        self.assertEqual(observed, {"GROKBUILD_SUBAGENT_CHILD": "1", "GROK_SANDBOX": None})

    def test_platform_sandbox_check_returns_mac_spi_integer(self) -> None:
        value = runner._platform_sandbox_check(os.getpid(), "file-read*", "/tmp")
        self.assertIsInstance(value, int)


if __name__ == "__main__":
    unittest.main()
