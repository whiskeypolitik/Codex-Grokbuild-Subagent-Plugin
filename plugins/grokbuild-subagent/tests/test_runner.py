"""Root and bounded-runner tests for Task 3.

The fixture repositories are disposable and live outside the source checkout.
The production runner is loaded lazily so the first TDD run is an assertion
failure rather than an import/collection error.
"""

from __future__ import annotations

import importlib
import os
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock


def _load_runner() -> Any:
    try:
        return importlib.import_module("bridge.runner")
    except (ImportError, ModuleNotFoundError):
        return None


class RunnerRootTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.runner = _load_runner()
        cls.fixture_root = Path(tempfile.mkdtemp(prefix="grokbuild-subagent-tests-", dir="/private/tmp"))
        cls.review_root = cls.fixture_root / "review-root"
        cls.review_root.mkdir()
        cls.primary = cls.fixture_root / "primary"
        cls.primary.mkdir()
        cls._git(cls.primary, "init", "-q")
        cls._git(cls.primary, "config", "user.email", "runner-tests@example.invalid")
        cls._git(cls.primary, "config", "user.name", "Runner Tests")
        (cls.primary / "tracked.txt").write_text("clean\n", encoding="utf-8")
        cls._git(cls.primary, "add", "tracked.txt")
        cls._git(cls.primary, "commit", "-qm", "initial")
        cls.linked = cls.fixture_root / "linked-detached"
        cls._git(cls.primary, "worktree", "add", "--detach", "-q", str(cls.linked), "HEAD")
        cls.bare = cls.fixture_root / "bare"
        cls._git(cls.fixture_root, "init", "--bare", "-q", str(cls.bare))

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.fixture_root, ignore_errors=True)

    def setUp(self) -> None:
        self._old_home = os.environ.get("HOME")
        self.test_home = Path(tempfile.mkdtemp(prefix="grokbuild-run-home-", dir="/private/tmp"))
        self._cleanup_pids: set[int] = set()
        os.environ["HOME"] = str(self.test_home)

    def tearDown(self) -> None:
        for pid in self._cleanup_pids:
            self._kill_pid(pid)
        if self._old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self._old_home
        shutil.rmtree(self.test_home, ignore_errors=True)

    @property
    def fake_grok(self) -> Path:
        return Path(__file__).parent / "fixtures" / "fake_grok.py"

    def execute_fake(
        self,
        mode: str = "valid",
        *,
        root: Path | None = None,
        tool_mode: str = "review",
        extra_env: dict[str, str] | None = None,
        cancellation: Any = None,
    ) -> dict[str, Any]:
        runner = self.require_runner()
        env = {"FAKE_GROK_MODE": mode}
        if extra_env:
            env.update(extra_env)
        with mock.patch.object(runner, "GROK_BIN", self.fake_grok):
            with mock.patch.dict(os.environ, env, clear=False):
                result = runner.execute(
                    tool_mode,
                    {"root": str((root or self.review_root).resolve()), "prompt": "Inspect the fixture."},
                    cancellation,
                )
        self.assertIsInstance(result, dict)
        return result

    def assert_error_code(self, result: dict[str, Any], code: str) -> None:
        self.assertEqual(result.get("outcome"), "error")
        self.assertEqual(result.get("code"), code)
        self.assertIsNone(result.get("report"))

    def test_production_deadline_relation_is_exact(self) -> None:
        runner = self.require_runner()
        self.assertEqual(
            runner.DEFAULT_WALL_TIMEOUT_SEC + runner.CLEANUP_RESERVE_SEC,
            runner.MCP_TOOL_TIMEOUT_SEC,
        )

    def test_preflight_time_consumes_end_to_end_budget_before_child_launch(self) -> None:
        runner = self.require_runner()

        class Clock:
            value = 0.0

            def monotonic(self) -> float:
                return self.value

        clock = Clock()
        run_calls: list[dict[str, Any]] = []

        def slow_probe(*, deadline: float | None = None) -> str:
            self.assertIsNotNone(deadline)
            clock.value = 0.21
            return "grok fake 9.9.9"

        def unexpected_child(*args: Any, **kwargs: Any) -> Any:
            run_calls.append({"args": args, "kwargs": kwargs})
            return b"", b"", 0, None

        with mock.patch.object(runner, "MCP_TOOL_TIMEOUT_SEC", 0.30), mock.patch.object(
            runner, "DEFAULT_WALL_TIMEOUT_SEC", 0.20
        ), mock.patch.object(runner, "CLEANUP_RESERVE_SEC", 0.10), mock.patch.object(
            runner.time, "monotonic", side_effect=clock.monotonic
        ), mock.patch.object(runner, "_probe_version", side_effect=slow_probe), mock.patch.object(
            runner, "_run_child", side_effect=unexpected_child
        ):
            result = runner.execute(
                "review",
                {"root": str(self.review_root), "prompt": "Inspect the fixture."},
                None,
            )

        self.assert_error_code(result, "GROK_TIMEOUT")
        self.assertEqual(run_calls, [])

    def test_grok_argv_is_exact_and_contains_no_superseded_flags(self) -> None:
        runner = self.require_runner()
        prompt_path = self.test_home / "prompt.txt"
        prompt_path.write_text("prompt\n", encoding="utf-8")
        root = self.review_root.resolve()
        expected_review = [
            "/Users/andrewgordon/.grok/bin/grok",
            "--cwd",
            str(root),
            "--prompt-file",
            str(prompt_path.resolve()),
            "--output-format",
            "plain",
            "--sandbox",
            "read-only",
        ]
        expected_task = expected_review[:-2] + ["--sandbox", "workspace", "--always-approve"]
        review = runner.grok_argv("review", prompt_path, root)
        task = runner.grok_argv("task", prompt_path, root)
        self.assertEqual(review, expected_review)
        self.assertEqual(task, expected_task)
        forbidden = {
            "--tools",
            "--disallowed-tools",
            "--deny",
            "--disable-web-search",
            "--no-memory",
            "--no-subagents",
            "--max-turns",
        }
        self.assertTrue(forbidden.isdisjoint(review + task))

    def test_valid_fake_child_returns_report_private_artifacts_and_provenance(self) -> None:
        runner = self.require_runner()
        argv_file = self.test_home / "argv.json"
        captured: list[dict[str, Any]] = []
        real_popen = runner.subprocess.Popen

        def capture_popen(*args: Any, **kwargs: Any) -> Any:
            process = real_popen(*args, **kwargs)
            argv = args[0] if args else kwargs.get("args")
            if argv and "--version" not in argv:
                captured.append({"argv": argv, "kwargs": kwargs, "process": process})
            return process

        with mock.patch.object(runner.subprocess, "Popen", side_effect=capture_popen):
            result = self.execute_fake(extra_env={"FAKE_GROK_ARGV_FILE": str(argv_file)})

        self.assertEqual(result["outcome"], "ok")
        self.assertEqual(result["code"], None)
        self.assertEqual(result["report"]["status"], "DONE")
        artifacts = result["artifacts"]
        self.assertIsInstance(artifacts, dict)
        run_dir = Path(artifacts["run_dir"])
        expected_root = self.test_home / "Library" / "Application Support" / "grokbuild-subagent" / "runs"
        self.assertTrue(run_dir.is_relative_to(expected_root))
        self.assertEqual(stat.S_IMODE(run_dir.stat().st_mode), 0o700)
        for key, value in artifacts.items():
            self.assertIsInstance(value, str, key)
            self.assertTrue(value.startswith("/"), key)
            self.assertNotIn("PRIVATE_FAKE_SECRET", value)
            if key != "run_dir":
                self.assertEqual(stat.S_IMODE(Path(value).stat().st_mode), 0o600, key)
        self.assertNotIn("PRIVATE_FAKE_SECRET", repr(result))
        provenance = json_load(Path(artifacts["provenance"]))
        self.assertEqual(provenance["root"], str(self.review_root.resolve()))
        self.assertEqual(provenance["prompt_path"], artifacts["prompt"])
        self.assertEqual(provenance["argv"][1:], json_load(argv_file))
        self.assertEqual(provenance["version"], "grok fake 9.9.9")
        self.assertEqual(captured[0]["kwargs"]["shell"], False)
        self.assertIs(captured[0]["kwargs"]["stdin"], runner.subprocess.DEVNULL)
        self.assertEqual(captured[0]["kwargs"]["cwd"], str(self.review_root.resolve()))
        self.assertEqual(captured[0]["kwargs"]["start_new_session"], True)
        prompt = Path(artifacts["prompt"]).read_text(encoding="utf-8")
        self.assertIn("Inspect the fixture.", prompt)
        self.assertIn(
            "Execution mode: review. Use the built-in read-only sandbox. Do not modify the repository.",
            prompt,
        )

    def test_exact_max_prompt_bytes_is_accepted_with_fixed_wrapper(self) -> None:
        runner = self.require_runner()
        from bridge.contracts import MAX_PROMPT_BYTES, build_prompt

        user_prompt = "p" * MAX_PROMPT_BYTES
        with mock.patch.object(runner, "GROK_BIN", self.fake_grok):
            with mock.patch.dict(os.environ, {"FAKE_GROK_MODE": "valid"}, clear=False):
                result = runner.execute(
                    "review",
                    {"root": str(self.review_root), "prompt": user_prompt},
                    None,
                )

        self.assertEqual(result["outcome"], "ok")
        self.assertEqual(result["code"], None)
        self.assertEqual(result["report"]["status"], "DONE")
        generated = Path(result["artifacts"]["prompt"]).read_bytes()
        self.assertEqual(generated, build_prompt("review", user_prompt).encode("utf-8"))
        self.assertGreater(len(generated), MAX_PROMPT_BYTES)

    def test_pre_run_invalid_input_has_null_artifacts_and_contract_shape(self) -> None:
        runner = self.require_runner()
        from bridge.contracts import result_payload

        injected = runner.BridgeFailure("INVALID_INPUT", "generated prompt rejected")
        with mock.patch.object(runner, "build_prompt", side_effect=injected):
            result = runner.execute(
                "review",
                {"root": str(self.review_root), "prompt": "Inspect the fixture."},
                None,
            )

        self.assertEqual(result, result_payload("error", "INVALID_INPUT", None, None))
        self.assertIsNone(result["artifacts"])

    def test_task_revalidates_worktree_and_uses_task_argv(self) -> None:
        runner = self.require_runner()
        calls: list[str] = []
        original_validate = runner.validate_linked_worktree

        def counting_validate(raw_root: str, **kwargs: Any) -> Path:
            calls.append(raw_root)
            return original_validate(raw_root, **kwargs)

        with mock.patch.object(runner, "validate_linked_worktree", side_effect=counting_validate):
            result = self.execute_fake(root=self.linked, tool_mode="task")
        self.assertEqual(result["outcome"], "ok")
        self.assertGreaterEqual(len(calls), 2)
        provenance = json_load(Path(result["artifacts"]["provenance"]))
        self.assertEqual(provenance["argv"][-3:], ["--sandbox", "workspace", "--always-approve"])

    def test_future_nonempty_version_is_accepted(self) -> None:
        result = self.execute_fake(extra_env={"FAKE_GROK_VERSION": "grok future-compatible 99.1"})
        self.assertEqual(result["outcome"], "ok")
        provenance = json_load(Path(result["artifacts"]["provenance"]))
        self.assertEqual(provenance["version"], "grok future-compatible 99.1")

    def test_oversized_version_stdout_maps_to_exec_error(self) -> None:
        result = self.execute_fake(extra_env={"FAKE_GROK_VERSION_MODE": "stdout_over"})
        self.assert_error_code(result, "GROK_EXEC_ERROR")

    def test_oversized_version_stderr_maps_to_exec_error(self) -> None:
        result = self.execute_fake(extra_env={"FAKE_GROK_VERSION_MODE": "stderr_over"})
        self.assert_error_code(result, "GROK_EXEC_ERROR")

    def test_missing_and_non_executable_grok_map_to_exec_error(self) -> None:
        runner = self.require_runner()
        missing = self.test_home / "missing-grok"
        with mock.patch.object(runner, "GROK_BIN", missing):
            missing_result = runner.execute(
                "review", {"root": str(self.review_root), "prompt": "Inspect."}, None
            )
        self.assert_error_code(missing_result, "GROK_EXEC_ERROR")
        nonexec = self.test_home / "nonexec-grok"
        shutil.copy2(self.fake_grok, nonexec)
        nonexec.chmod(0o600)
        with mock.patch.object(runner, "GROK_BIN", nonexec):
            nonexec_result = runner.execute(
                "review", {"root": str(self.review_root), "prompt": "Inspect."}, None
            )
        self.assert_error_code(nonexec_result, "GROK_EXEC_ERROR")

    def test_malformed_stdout_over_bound_streams_exit_and_fail_open_warning_map_typed_errors(self) -> None:
        self.assert_error_code(self.execute_fake("malformed"), "GROK_REPORT_ERROR")
        self.assert_error_code(self.execute_fake("stdout_over"), "GROK_REPORT_ERROR")
        self.assert_error_code(self.execute_fake("stderr_over"), "GROK_REPORT_ERROR")
        self.assert_error_code(self.execute_fake("post_exit_over"), "GROK_REPORT_ERROR")
        self.assert_error_code(self.execute_fake("exit"), "GROK_EXIT_ERROR")
        self.assert_error_code(self.execute_fake("warning"), "GROK_SANDBOX_ERROR")

    def test_symlinked_runs_root_is_rejected_without_artifact_escape(self) -> None:
        runner = self.require_runner()
        expected_root = self.test_home / "Library" / "Application Support" / "grokbuild-subagent" / "runs"
        expected_root.parent.mkdir(parents=True)
        escape_root = self.fixture_root / "artifact-escape"
        escape_root.mkdir()
        expected_root.symlink_to(escape_root, target_is_directory=True)

        with self.assertRaises(runner.BridgeFailure) as raised:
            runner.create_run()
        self.assertEqual(raised.exception.code, "ARTIFACT_ERROR")

        with mock.patch.object(runner, "GROK_BIN", self.fake_grok):
            with mock.patch.dict(os.environ, {"FAKE_GROK_MODE": "valid"}, clear=False):
                result = runner.execute(
                    "review",
                    {"root": str(self.review_root), "prompt": "Inspect the fixture."},
                    None,
                )
        self.assert_error_code(result, "ARTIFACT_ERROR")
        self.assertIsNone(result["artifacts"])
        self.assertEqual(list(escape_root.iterdir()), [])

    def test_unhashable_or_non_string_direct_modes_map_to_invalid_input(self) -> None:
        runner = self.require_runner()
        prompt_path = self.test_home / "prompt.txt"
        prompt_path.write_text("prompt\n", encoding="utf-8")
        for mode in ([], {}, 1, None):
            with self.subTest(mode=mode):
                result = runner.execute(
                    mode,
                    {"root": str(self.review_root), "prompt": "Inspect the fixture."},
                    None,
                )
                self.assert_error_code(result, "INVALID_INPUT")
                with self.assertRaises(runner.BridgeFailure) as raised:
                    runner.grok_argv(mode, prompt_path, self.review_root)
                self.assertEqual(raised.exception.code, "INVALID_INPUT")

    def test_secret_stderr_is_private_and_not_returned(self) -> None:
        result = self.execute_fake("secret")
        self.assertEqual(result["outcome"], "ok")
        self.assertNotIn("PRIVATE_FAKE_SECRET_DO_NOT_RETURN", repr(result))
        stderr = Path(result["artifacts"]["stderr"]).read_text(encoding="utf-8")
        self.assertIn("PRIVATE_FAKE_SECRET_DO_NOT_RETURN", stderr)

    def test_cancellation_terminates_and_reaps_fake_child(self) -> None:
        runner = self.require_runner()
        token = runner.CancellationToken()
        argv_file = self.test_home / "cancel-argv.json"
        descendant_pid_file = self.test_home / "cancel-descendant.pid"
        descendant_status_file = self.test_home / "cancel-descendant-status.json"
        holder: dict[str, Any] = {}
        captured: list[Any] = []

        real_popen = runner.subprocess.Popen

        def capture_popen(*args: Any, **kwargs: Any) -> Any:
            process = real_popen(*args, **kwargs)
            argv = args[0] if args else kwargs.get("args")
            if argv and "--version" not in argv:
                captured.append(process)
            return process

        def call() -> None:
            holder["result"] = self.execute_fake(
                "cancel",
                extra_env={
                    "FAKE_GROK_ARGV_FILE": str(argv_file),
                    "FAKE_GROK_SLEEP": "5",
                    "FAKE_GROK_CHILD_PID_FILE": str(descendant_pid_file),
                    "FAKE_GROK_DESCENDANT_STATUS_FILE": str(descendant_status_file),
                },
                cancellation=token,
            )

        with mock.patch.object(runner.subprocess, "Popen", side_effect=capture_popen):
            thread = threading.Thread(target=call)
            thread.start()
            deadline = time.monotonic() + 2.0
            while (
                (not argv_file.exists() or not descendant_pid_file.exists())
                and time.monotonic() < deadline
            ):
                time.sleep(0.01)
            self.assertTrue(argv_file.exists(), "fake child did not launch")
            self.assertTrue(descendant_pid_file.exists(), "fake descendant did not launch")
            token.cancel()
            thread.join(2.0)
        self.assertFalse(thread.is_alive(), "cancellation did not finish before cleanup reserve")
        result = holder["result"]
        self.assert_error_code(result, "GROK_CANCELLED")
        self.assertEqual(len(captured), 1)
        self.assertIsNotNone(captured[0].poll())
        descendant_pid = int(descendant_pid_file.read_text(encoding="ascii"))
        descendant_status = json_load(descendant_status_file)
        self.assertIsNotNone(descendant_status["descendant_returncode"])
        self.assert_pid_reaped(descendant_pid)
        print(
            "lifecycle evidence: "
            f"child_pid={captured[0].pid} child_poll={captured[0].poll()} "
            f"descendant_pid={descendant_pid} "
            f"descendant_returncode={descendant_status['descendant_returncode']} "
            "descendant_reaped=True"
        )

    def test_cancellation_kills_group_descendant_when_leader_exits(self) -> None:
        runner = self.require_runner()
        token = runner.CancellationToken()
        argv_file = self.test_home / "leader-exits-argv.json"
        descendant_pid_file = self.test_home / "leader-exits-descendant.pid"
        descendant_ready_file = self.test_home / "leader-exits-descendant.ready"
        holder: dict[str, Any] = {}
        captured: list[Any] = []
        real_popen = runner.subprocess.Popen

        def capture_popen(*args: Any, **kwargs: Any) -> Any:
            process = real_popen(*args, **kwargs)
            argv = args[0] if args else kwargs.get("args")
            if argv and "--version" not in argv:
                captured.append(process)
            return process

        def call() -> None:
            holder["result"] = self.execute_fake(
                "leader_exits",
                extra_env={
                    "FAKE_GROK_ARGV_FILE": str(argv_file),
                    "FAKE_GROK_SLEEP": "5",
                    "FAKE_GROK_CHILD_PID_FILE": str(descendant_pid_file),
                    "FAKE_GROK_DESCENDANT_READY_FILE": str(descendant_ready_file),
                },
                cancellation=token,
            )

        thread = threading.Thread(target=call)
        descendant_pid: int | None = None

        try:
            with mock.patch.object(runner.subprocess, "Popen", side_effect=capture_popen):
                thread.start()
                deadline = time.monotonic() + 2.0
                while not descendant_pid_file.exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(descendant_pid_file.exists(), "leader-exit fake did not launch descendant")
                descendant_pid = int(descendant_pid_file.read_text(encoding="ascii"))
                self._cleanup_pids.add(descendant_pid)
                token.cancel()
                thread.join(2.0)
            self.assertFalse(thread.is_alive(), "cancellation did not finish before cleanup reserve")
            self.assert_error_code(holder["result"], "GROK_CANCELLED")
            self.assertEqual(len(captured), 1)
            self.assertIsNotNone(captured[0].poll())
            self.assert_pid_reaped(descendant_pid)
            print(
                "leader-exit lifecycle evidence: "
                f"child_pid={captured[0].pid} child_poll={captured[0].poll()} "
                f"descendant_pid={descendant_pid} descendant_reaped=True"
            )
        finally:
            if thread.is_alive():
                if descendant_pid is not None:
                    self._kill_pid(descendant_pid)
                token.cancel()
                thread.join(2.0)

    def test_client_disconnect_alias_cancels_and_reaps_fake_child(self) -> None:
        runner = self.require_runner()
        token = runner.CancellationToken()
        argv_file = self.test_home / "disconnect-argv.json"
        holder: dict[str, Any] = {}

        def call() -> None:
            holder["result"] = self.execute_fake(
                "cancel",
                extra_env={"FAKE_GROK_ARGV_FILE": str(argv_file), "FAKE_GROK_SLEEP": "5"},
                cancellation=token,
            )

        thread = threading.Thread(target=call)
        thread.start()
        deadline = time.monotonic() + 2.0
        while not argv_file.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(argv_file.exists(), "fake child did not launch")
        token.disconnect()
        thread.join(2.0)
        self.assertFalse(thread.is_alive(), "disconnect did not finish before cleanup reserve")
        self.assert_error_code(holder["result"], "GROK_CANCELLED")

    def test_scaled_timeout_returns_before_host_deadline_and_reaps_child(self) -> None:
        runner = self.require_runner()
        argv_file = self.test_home / "timeout-argv.json"
        descendant_pid_file = self.test_home / "timeout-descendant.pid"
        descendant_status_file = self.test_home / "timeout-descendant-status.json"
        captured: list[Any] = []
        real_popen = runner.subprocess.Popen

        def capture_popen(*args: Any, **kwargs: Any) -> Any:
            process = real_popen(*args, **kwargs)
            argv = args[0] if args else kwargs.get("args")
            if argv and "--version" not in argv:
                captured.append(process)
            return process

        with mock.patch.object(runner, "DEFAULT_WALL_TIMEOUT_SEC", 0.20), mock.patch.object(
            runner, "CLEANUP_RESERVE_SEC", 0.30
        ), mock.patch.object(runner, "MCP_TOOL_TIMEOUT_SEC", 0.50):
            with mock.patch.object(runner.subprocess, "Popen", side_effect=capture_popen):
                started = time.monotonic()
                result = self.execute_fake(
                    "timeout",
                    extra_env={
                        "FAKE_GROK_ARGV_FILE": str(argv_file),
                        "FAKE_GROK_SLEEP": "5",
                        "FAKE_GROK_CHILD_PID_FILE": str(descendant_pid_file),
                        "FAKE_GROK_DESCENDANT_STATUS_FILE": str(descendant_status_file),
                    },
                )
                elapsed = time.monotonic() - started
        self.assertLess(elapsed, 0.50)
        self.assert_error_code(result, "GROK_TIMEOUT")
        self.assertTrue(Path(result["artifacts"]["result"]).exists())
        self.assertEqual(len(captured), 1)
        self.assertIsNotNone(captured[0].poll())
        descendant_pid = int(descendant_pid_file.read_text(encoding="ascii"))
        descendant_status = json_load(descendant_status_file)
        self.assertIsNotNone(descendant_status["descendant_returncode"])
        self.assert_pid_reaped(descendant_pid)
        print(
            "lifecycle evidence: "
            f"child_pid={captured[0].pid} child_poll={captured[0].poll()} "
            f"descendant_pid={descendant_pid} "
            f"descendant_returncode={descendant_status['descendant_returncode']} "
            "descendant_reaped=True"
        )

    def test_slow_artifact_finalization_returns_typed_result_before_host_deadline(self) -> None:
        runner = self.require_runner()
        entered = threading.Event()
        release = threading.Event()
        real_write_private = runner._write_private

        def stalled_write(path: Path, data: bytes) -> None:
            if path.name == "stdout.bin":
                entered.set()
                release.wait(1.0)
            real_write_private(path, data)

        with mock.patch.object(runner, "DEFAULT_WALL_TIMEOUT_SEC", 0.08), mock.patch.object(
            runner, "CLEANUP_RESERVE_SEC", 0.12
        ), mock.patch.object(runner, "MCP_TOOL_TIMEOUT_SEC", 0.20), mock.patch.object(
            runner, "_write_private", side_effect=stalled_write
        ):
            started = time.monotonic()
            result = self.execute_fake("valid")
            elapsed = time.monotonic() - started

        self.assertTrue(entered.is_set())
        release.set()
        self.assertLess(elapsed, 0.20)
        self.assertEqual(result.get("outcome"), "error")
        self.assertEqual(result.get("code"), "ARTIFACT_ERROR")
        self.assertIsNone(result.get("report"))

    def test_slow_result_serialization_returns_typed_result_before_host_deadline(self) -> None:
        runner = self.require_runner()
        entered = threading.Event()
        release = threading.Event()
        real_write_json_private = runner._write_json_private

        def stalled_json(path: Path, value: dict[str, Any]) -> None:
            if path.name == "result.json":
                entered.set()
                release.wait(1.0)
            real_write_json_private(path, value)

        with mock.patch.object(runner, "DEFAULT_WALL_TIMEOUT_SEC", 0.08), mock.patch.object(
            runner, "CLEANUP_RESERVE_SEC", 0.12
        ), mock.patch.object(runner, "MCP_TOOL_TIMEOUT_SEC", 0.20), mock.patch.object(
            runner, "_write_json_private", side_effect=stalled_json
        ):
            started = time.monotonic()
            result = self.execute_fake("valid")
            elapsed = time.monotonic() - started

        self.assertTrue(entered.is_set())
        release.set()
        self.assertLess(elapsed, 0.20)
        self.assertEqual(result.get("outcome"), "error")
        self.assertEqual(result.get("code"), "ARTIFACT_ERROR")
        self.assertIsNone(result.get("report"))

    @staticmethod
    def _git(cwd: Path, *args: str) -> str:
        completed = subprocess.run(
            ["git", "-C", str(cwd), *args],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        return completed.stdout

    def require_runner(self) -> Any:
        if self.runner is None:
            self.fail("bridge.runner is missing; implement Task 3 before running runner tests")
        return self.runner

    def assert_bridge_failure(self, callback: Any, code: str) -> None:
        runner = self.require_runner()
        try:
            callback()
        except runner.BridgeFailure as raised:
            self.assertEqual(raised.code, code)
        except Exception as raised:  # pragma: no cover - turns leaks into assertion RED
            self.fail(f"expected BridgeFailure({code}), got {type(raised).__name__}: {raised}")
        else:
            self.fail(f"expected BridgeFailure({code})")

    def assert_pid_reaped(self, pid: int) -> None:
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            except PermissionError:
                return
            time.sleep(0.01)
        self.fail(f"descendant pid {pid} was not dead after parent reaped it")

    @staticmethod
    def _kill_pid(pid: int) -> None:
        try:
            os.kill(pid, 9)
        except (OSError, ProcessLookupError):
            return
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except (OSError, ProcessLookupError):
                return
            time.sleep(0.01)

    def test_review_root_accepts_canonical_existing_directory(self) -> None:
        runner = self.require_runner()
        nested = self.review_root / "nested"
        nested.mkdir()
        self.assertEqual(runner.validate_review_root(str(nested)), nested.resolve())

    def test_review_root_rejects_missing_and_non_directory(self) -> None:
        self.assert_bridge_failure(
            lambda: self.require_runner().validate_review_root(str(self.fixture_root / "missing")),
            "INVALID_ROOT",
        )
        file_path = self.fixture_root / "not-a-directory"
        file_path.write_text("file\n", encoding="utf-8")
        self.assert_bridge_failure(
            lambda: self.require_runner().validate_review_root(str(file_path)),
            "INVALID_ROOT",
        )

    def test_linked_worktree_rejects_primary_checkout(self) -> None:
        self.assert_bridge_failure(
            lambda: self.require_runner().validate_linked_worktree(str(self.primary)),
            "INVALID_WORKTREE",
        )

    def test_linked_worktree_rejects_bare_repository(self) -> None:
        self.assert_bridge_failure(
            lambda: self.require_runner().validate_linked_worktree(str(self.bare)),
            "INVALID_WORKTREE",
        )

    def test_linked_worktree_rejects_subdirectory(self) -> None:
        subdirectory = self.primary / "subdirectory"
        subdirectory.mkdir()
        self.assert_bridge_failure(
            lambda: self.require_runner().validate_linked_worktree(str(subdirectory)),
            "INVALID_WORKTREE",
        )

    def test_linked_worktree_rejects_malformed_git_control_file(self) -> None:
        malformed = self.fixture_root / "malformed"
        malformed.mkdir()
        (malformed / ".git").write_text("not a gitdir control file\n", encoding="utf-8")
        self.assert_bridge_failure(
            lambda: self.require_runner().validate_linked_worktree(str(malformed)),
            "INVALID_WORKTREE",
        )

    def test_linked_worktree_rejects_dirty_worktree(self) -> None:
        dirty_file = self.linked / "tracked.txt"
        dirty_file.write_text("dirty\n", encoding="utf-8")
        try:
            self.assert_bridge_failure(
                lambda: self.require_runner().validate_linked_worktree(str(self.linked)),
                "INVALID_WORKTREE",
            )
        finally:
            dirty_file.write_text("clean\n", encoding="utf-8")

    def test_linked_worktree_accepts_clean_detached_worktree(self) -> None:
        self.assertEqual(
            self.require_runner().validate_linked_worktree(str(self.linked)),
            self.linked.resolve(),
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()


def json_load(path: Path) -> Any:
    import json

    return json.loads(path.read_text(encoding="utf-8"))
