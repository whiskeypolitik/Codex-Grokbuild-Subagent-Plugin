"""Gate 2 ACP-only runner tests."""

from __future__ import annotations

import json
import os
import platform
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

    def run_fake(
        self,
        mode: str = "success",
        *,
        root: Path | None = None,
        probe: Probe | None = None,
        token: runner.CancellationToken | None = None,
        tool_mode: str = "review",
        prompt: str = "Inspect target.",
    ) -> dict[str, object]:
        probe = probe or Probe()
        frames = self.home / f"{mode}.ndjson"
        descendant = self.home / f"{mode}.pid"
        command = [sys.executable, os.fspath(FAKE_ACP), "agent", "--no-leader", "--always-approve", "stdio"]
        environment = {"HOME": os.fspath(self.home), "FAKE_ACP_MODE": mode, "FAKE_ACP_FRAMES": os.fspath(frames), "FAKE_ACP_DESCENDANT_PID": os.fspath(descendant)}
        with mock.patch.object(runner, "SANDBOX_EXEC", None), mock.patch.object(runner, "ACP_COMMAND", command), mock.patch.object(runner, "GROK_BIN", Path(os.sys.executable)), mock.patch.object(runner, "_new_probe", return_value=probe), mock.patch.dict(os.environ, environment, clear=False):
            result = runner.execute(tool_mode, {"root": os.fspath(root or self.root), "prompt": prompt}, token)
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
        grok = Path.home() / ".grok/bin/grok"
        self.assertEqual(runner.GROK_BIN, grok)
        self.assertEqual(runner.ACP_COMMAND, [str(grok), "agent", "--no-leader", "--always-approve", "stdio"])
        self.assertNotIn("--prompt-file", runner.ACP_COMMAND)
        self.assertNotIn("--output-format", runner.ACP_COMMAND)
        source = Path(runner.__file__).read_text(encoding="utf-8")
        self.assertNotIn("/Users/andrewgordon/.grok/bin/grok", source)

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

    def test_task_completion_projects_post_run_git_status(self) -> None:
        real_spawn = runner._spawn
        real_status = runner._status_bytes
        status_roots: list[Path] = []

        def spawn_and_change(*args: object, **kwargs: object) -> object:
            process = real_spawn(*args, **kwargs)
            (self.linked / "target.txt").write_text("after\n", encoding="utf-8")
            (self.linked / "generated.txt").write_text("new\n", encoding="utf-8")
            return process

        def capture_status(root: Path) -> bytes:
            status_roots.append(root)
            return real_status(root)

        with mock.patch.object(runner, "_spawn", side_effect=spawn_and_change), mock.patch.object(
            runner, "_status_bytes", side_effect=capture_status
        ):
            result = self.run_fake(root=self.linked, tool_mode="task")
        self.assertEqual(result["outcome"], "ok")
        self.assertEqual(
            sorted(result["result"]["changed_files"], key=lambda item: item["path"]),
            [
                {"path": "generated.txt", "kind": "untracked"},
                {"path": "target.txt", "kind": "modified"},
            ],
        )
        self.assertEqual(status_roots, [self.linked.resolve()])

    def test_changed_status_parser_returns_safe_kinds_and_rename_destination_only(self) -> None:
        # Git's real porcelain-v1 -z ordering is destination first, source second.
        raw = b" M target.txt\x00?? new.txt\x00R  new-name.txt\x00old-name.txt\x00D  gone.txt\x00"
        changed = runner._changed_files(raw)
        self.assertEqual([(item.path, item.kind) for item in changed], [("target.txt", "modified"), ("new.txt", "untracked"), ("new-name.txt", "renamed"), ("gone.txt", "deleted")])

    def test_real_git_rename_status_projects_destination_only(self) -> None:
        old = self.root / "old-name.txt"
        new = self.root / "new-name.txt"
        old.write_text("rename me\n", encoding="utf-8")
        git(self.root, "add", "old-name.txt")
        git(self.root, "commit", "-qm", "add rename fixture")
        git(self.root, "mv", "old-name.txt", "new-name.txt")
        raw = runner._status_bytes(self.root)
        self.assertIn(b"R  new-name.txt\x00old-name.txt\x00", raw)
        changed = runner._changed_files(raw)
        self.assertEqual([(item.path, item.kind) for item in changed], [("new-name.txt", "renamed")])

    def test_platform_sandbox_check_uses_path_filter_contract(self) -> None:
        calls: list[tuple[object, ...]] = []

        class FakeFunction:
            restype: object = None

            def __call__(self, *args: object) -> int:
                calls.append(args)
                return 1

        class FakeLibrary:
            sandbox_check = FakeFunction()

        with mock.patch.object(runner.ctypes, "CDLL", return_value=FakeLibrary()):
            value = runner._platform_sandbox_check(1234, "file-write*", "/private/tmp/denied/file")
        self.assertEqual(value, 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], 1234)
        self.assertEqual(calls[0][1], b"file-write*")
        self.assertEqual(calls[0][2], runner.SANDBOX_FILTER_PATH | runner.SANDBOX_CHECK_NO_REPORT)
        self.assertEqual(calls[0][3].value, b"/private/tmp/denied/file")

    def test_real_macos_sandbox_check_distinguishes_denied_and_allowed_paths(self) -> None:
        self.assertEqual(platform.system(), "Darwin")
        sandbox_exec = shutil.which("sandbox-exec")
        self.assertIsNotNone(sandbox_exec)
        allowed = self.home / "allowed"
        denied = self.home / "denied"
        allowed.mkdir()
        denied.mkdir()
        allowed_target = allowed / "allowed.txt"
        denied_target = denied / "denied.txt"
        allowed_target.write_text("before\n", encoding="utf-8")
        denied_target.write_text("before\n", encoding="utf-8")
        pid_file = allowed / "sandbox-child.pid"
        report_file = allowed / "sandbox-child-report.json"
        profile = " ".join(
            (
                "(version 1)",
                "(deny default)",
                "(allow process*)",
                "(allow file-read* (subpath \"/\"))",
                f"(allow file-write* (subpath \"{allowed}\"))",
            )
        )
        script = (
            "import json,os,time; "
            f"open({os.fspath(pid_file)!r}, 'w').write(str(os.getpid())); "
            "writes=[]; "
            f"\nfor path in ({os.fspath(allowed_target)!r}, {os.fspath(denied_target)!r}):\n"
            "  try:\n    open(path, 'a').write('child\\n'); writes.append({'path': path, 'rc': 0})\n"
            "  except OSError as exc:\n    writes.append({'path': path, 'rc': int(getattr(exc, 'errno', -1) or -1)})\n"
            f"open({os.fspath(report_file)!r}, 'w').write(json.dumps(writes)); "
            "time.sleep(30)"
        )
        process = subprocess.Popen(
            [sandbox_exec, "-p", profile, sys.executable, "-c", script],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        try:
            deadline = time.monotonic() + 5.0
            while not pid_file.exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertTrue(pid_file.exists(), process.stderr.read().decode("utf-8", "replace") if process.poll() else "sandbox child did not start")
            report_deadline = time.monotonic() + 5.0
            while not report_file.exists() and time.monotonic() < report_deadline:
                time.sleep(0.01)
            self.assertTrue(report_file.exists())
            writes = json.loads(report_file.read_text(encoding="utf-8"))
            self.assertEqual([item["rc"] for item in writes], [0, 1])
            child_pid = int(pid_file.read_text(encoding="ascii"))
            denied_result = runner._platform_sandbox_check(child_pid, "file-write*", os.fspath(denied_target))
            allowed_result = runner._platform_sandbox_check(child_pid, "file-write*", os.fspath(allowed_target))
            self.assertNotEqual(denied_result, 0)
            self.assertEqual(allowed_result, 0)
        finally:
            try:
                os.killpg(process.pid, 9)
            except OSError:
                pass
            process.wait(timeout=5)
            if process.stderr is not None:
                process.stderr.close()

    def test_user_prompt_injected_cap_is_accepted_and_cap_plus_one_is_rejected_before_spawn(self) -> None:
        from bridge import contracts

        prompt_limit = 8
        wrapped_limit = prompt_limit + contracts.MAX_PROMPT_WRAPPER_BYTES
        exact = "p" * prompt_limit
        spawned: list[object] = []
        command = [sys.executable, os.fspath(FAKE_ACP), "agent", "--no-leader", "--always-approve", "stdio"]
        environment = {
            "HOME": os.fspath(self.home),
            "FAKE_ACP_MODE": "success",
            "FAKE_ACP_FRAMES": os.fspath(self.home / "exact.ndjson"),
            "FAKE_ACP_DESCENDANT_PID": os.fspath(self.home / "exact.pid"),
        }
        real_spawn = runner._spawn

        def capture_spawn(*args: object, **kwargs: object) -> object:
            process = real_spawn(*args, **kwargs)
            spawned.append(process)
            return process

        with mock.patch.object(contracts, "MAX_PROMPT_BYTES", prompt_limit), mock.patch.object(
            runner, "MAX_WRAPPED_PROMPT_BYTES", wrapped_limit
        ), mock.patch.object(runner.acp, "MAX_WRAPPED_PROMPT_BYTES", wrapped_limit), mock.patch.object(
            runner, "SANDBOX_EXEC", None
        ), mock.patch.object(runner, "ACP_COMMAND", command), mock.patch.object(
            runner, "GROK_BIN", Path(sys.executable)
        ), mock.patch.object(runner, "_new_probe", return_value=Probe()), mock.patch.object(
            runner, "_spawn", side_effect=capture_spawn
        ), mock.patch.dict(os.environ, environment, clear=False):
            accepted = runner.execute("review", {"root": os.fspath(self.root), "prompt": exact})
            rejected = runner.execute("review", {"root": os.fspath(self.root), "prompt": exact + "x"})
        self.assertEqual(accepted["outcome"], "ok")
        self.assertEqual(rejected, {"outcome": "error", "code": "INVALID_INPUT", "result": None, "artifacts": None})
        self.assertEqual(len(spawned), 1)
        generated = Path(accepted["artifacts"]["prompt"]).read_bytes()
        self.assertGreater(len(generated), prompt_limit)
        self.assertLessEqual(len(generated), wrapped_limit)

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

    def test_review_command_wraps_child_with_fixed_outer_root_write_deny(self) -> None:
        special_root = self.home / 'repo-😀"\\\n\t\r\x01\x7f'
        special_root.mkdir()
        child = ["/Users/example/.grok/bin/grok", "agent", "stdio"]
        git_dirs = (self.root / ".git", self.root / ".git")
        wrapped = runner._sandbox_command(child, special_root, "review", git_dirs=git_dirs)
        self.assertEqual(wrapped[0], os.fspath(runner.SANDBOX_EXEC))
        self.assertEqual(
            wrapped[1:7],
            [
                "-D",
                f"{runner._SANDBOX_ROOT_PARAM}={special_root.resolve()}",
                "-D",
                f"GROKBUILD_REVIEW_GIT_DIR={git_dirs[0]}",
                "-D",
                f"GROKBUILD_REVIEW_GIT_COMMON_DIR={git_dirs[1]}",
            ],
        )
        self.assertEqual(wrapped[7:9], ["-p", runner._REVIEW_SEATBELT_PROFILE])
        self.assertEqual(wrapped[9:], child)
        self.assertIn("(allow default)", runner._REVIEW_SEATBELT_PROFILE)
        self.assertIn("(deny file-write*", runner._REVIEW_SEATBELT_PROFILE)
        self.assertIn('(param "GROKBUILD_REVIEW_GIT_DIR")', runner._REVIEW_SEATBELT_PROFILE)
        self.assertIn('(param "GROKBUILD_REVIEW_GIT_COMMON_DIR")', runner._REVIEW_SEATBELT_PROFILE)

    def test_review_wrapper_apply_failure_maps_to_sandbox_error(self) -> None:
        wrapper = self.home / "sandbox-exec"
        wrapper.write_text(
            "#!/opt/homebrew/bin/python3\n"
            "import sys\n"
            "sys.stderr.write('sandbox-exec: sandbox_apply: Operation not permitted\\n')\n"
            "raise SystemExit(1)\n",
            encoding="utf-8",
        )
        wrapper.chmod(0o700)
        command = [sys.executable, os.fspath(FAKE_ACP), "agent", "stdio"]
        with mock.patch.object(runner, "SANDBOX_EXEC", wrapper), mock.patch.object(
            runner, "ACP_COMMAND", command
        ), mock.patch.object(runner, "GROK_BIN", Path(sys.executable)), mock.patch.object(
            runner, "_new_probe", return_value=Probe()
        ), mock.patch.dict(os.environ, {"HOME": os.fspath(self.home)}, clear=False):
            result = runner.execute("review", {"root": os.fspath(self.root), "prompt": "Inspect."})
        self.assertEqual(result["outcome"], "error")
        self.assertEqual(result["code"], "ACP_SANDBOX_ERROR")

    def test_review_wrapper_profile_failure_maps_to_sandbox_error(self) -> None:
        wrapper = self.home / "sandbox-exec"
        wrapper.write_text(
            "#!/opt/homebrew/bin/python3\n"
            "import sys\n"
            "sys.stderr.write('sandbox-exec: profile compilation failed\\n')\n"
            "raise SystemExit(65)\n",
            encoding="utf-8",
        )
        wrapper.chmod(0o700)
        command = [sys.executable, os.fspath(FAKE_ACP), "agent", "stdio"]
        with mock.patch.object(runner, "SANDBOX_EXEC", wrapper), mock.patch.object(
            runner, "ACP_COMMAND", command
        ), mock.patch.object(runner, "GROK_BIN", Path(sys.executable)), mock.patch.object(
            runner, "_new_probe", return_value=Probe()
        ), mock.patch.dict(os.environ, {"HOME": os.fspath(self.home)}, clear=False):
            result = runner.execute("review", {"root": os.fspath(self.root), "prompt": "Inspect."})
        self.assertEqual(result["outcome"], "error")
        self.assertEqual(result["code"], "ACP_SANDBOX_ERROR")

    def test_sandbox_exec_marker_after_initialize_is_not_wrapper_failure(self) -> None:
        transport = mock.Mock(
            stderr=b"sandbox-exec: profile compilation failed\n",
            transcript=b'{"jsonrpc":"2.0","id":1,"result":{}}\n',
        )
        self.assertFalse(runner._sandbox_wrapper_failed(transport))

    def test_sandbox_exec_parameter_diagnostics_map_to_sandbox_error(self) -> None:
        for diagnostic in (
            b"sandbox-exec: unbound variable: GROKBUILD_REVIEW_ROOT\n",
            b"sandbox-exec: invalid data type of path filter; expected pattern, got boolean\n",
        ):
            with self.subTest(diagnostic=diagnostic):
                transport = mock.Mock(stderr=diagnostic, transcript=b"")
                self.assertEqual(runner._sandbox_wrapper_failed(transport), "ACP_SANDBOX_ERROR")

    def test_generic_pre_initialize_child_syntax_error_is_not_wrapper_failure(self) -> None:
        wrapper = self.home / "sandbox-exec"
        wrapper.write_text(
            "#!/opt/homebrew/bin/python3\n"
            "import os\n"
            "import sys\n"
            "child = sys.argv[sys.argv.index('-p') + 2:]\n"
            "os.execv(child[0], child)\n",
            encoding="utf-8",
        )
        wrapper.chmod(0o700)
        child = [sys.executable, "-c", "import sys; sys.stderr.write('syntax error: child diagnostic\\n'); raise SystemExit(1)"]
        with mock.patch.object(runner, "SANDBOX_EXEC", wrapper), mock.patch.object(
            runner, "ACP_COMMAND", child
        ), mock.patch.object(runner, "GROK_BIN", Path(sys.executable)), mock.patch.object(
            runner, "_new_probe", return_value=Probe()
        ), mock.patch.dict(os.environ, {"HOME": os.fspath(self.home)}, clear=False):
            result = runner.execute("review", {"root": os.fspath(self.root), "prompt": "Inspect."})
        self.assertEqual(result["outcome"], "error")
        self.assertEqual(result["code"], "ACP_PROTOCOL_ERROR")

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

    # Restored baseline runner coverage, reconciled to ACP-only execution.
    def test_production_deadline_relation_is_exact(self) -> None:
        self.assertEqual(
            runner.DEFAULT_WALL_TIMEOUT_SEC + runner.CLEANUP_RESERVE_SEC,
            runner.MCP_TOOL_TIMEOUT_SEC,
        )

    def test_wrapped_prompt_bound_accounts_for_fixed_mode_instruction_with_injected_limit(self) -> None:
        from bridge import contracts

        prompt_limit = 8
        wrapped_limit = prompt_limit + contracts.MAX_PROMPT_WRAPPER_BYTES
        with mock.patch.object(contracts, "MAX_PROMPT_BYTES", prompt_limit):
            wrapped = contracts.build_prompt("review", "p" * prompt_limit).encode("utf-8")
        self.assertGreater(len(wrapped), prompt_limit)
        self.assertLessEqual(len(wrapped), wrapped_limit)

    def test_pre_run_prompt_failure_has_no_artifacts(self) -> None:
        with mock.patch.object(runner, "build_prompt", side_effect=runner.BridgeFailure("INVALID_INPUT", "bad prompt")):
            result = runner.execute("review", {"root": os.fspath(self.root), "prompt": "Inspect."})
        self.assertEqual(result, {"outcome": "error", "code": "INVALID_INPUT", "result": None, "artifacts": None})

    def test_task_revalidates_clean_linked_worktree_before_spawn(self) -> None:
        calls: list[Path] = []
        original = runner.validate_linked_worktree

        def wrapped(raw_root: object, **kwargs: object) -> Path:
            result = original(raw_root, **kwargs)
            calls.append(result)
            return result

        with mock.patch.object(runner, "validate_linked_worktree", side_effect=wrapped):
            result = self.run_fake(root=self.linked, tool_mode="task")
        self.assertEqual(result["outcome"], "ok")
        self.assertGreaterEqual(len(calls), 2)

    def test_missing_child_binary_maps_to_grok_exec_error(self) -> None:
        missing = self.home / "missing-grok"
        wrapper = self.home / "sandbox-exec"
        wrapper.write_text(
            "#!/opt/homebrew/bin/python3\n"
            "import sys\n"
            f"sys.stderr.write(\"sandbox-exec: execvp() of '{missing}' failed: No such file or directory\\n\")\n"
            "raise SystemExit(1)\n",
            encoding="utf-8",
        )
        wrapper.chmod(0o700)
        with mock.patch.object(runner, "SANDBOX_EXEC", wrapper), mock.patch.object(
            runner, "ACP_COMMAND", [os.fspath(missing)]
        ), mock.patch.object(runner, "GROK_BIN", missing), mock.patch.dict(
            os.environ, {"HOME": os.fspath(self.home)}, clear=False
        ):
            result = runner.execute("review", {"root": os.fspath(self.root), "prompt": "Inspect."})
        self.assertEqual(result["outcome"], "error")
        self.assertEqual(result["code"], "GROK_EXEC_ERROR")

    def test_bad_response_id_maps_to_typed_protocol_error(self) -> None:
        result = self.run_fake("bad_id")
        self.assertEqual(result["outcome"], "error")
        self.assertEqual(result["code"], "ACP_PROTOCOL_ERROR")

    def test_symlinked_artifact_root_is_rejected_without_escape(self) -> None:
        runs = self.home / "Library" / "Application Support" / "grokbuild-subagent" / "runs"
        runs.parent.mkdir(parents=True)
        escape = self.home / "escape"
        escape.mkdir()
        runs.symlink_to(escape, target_is_directory=True)
        with mock.patch.dict(os.environ, {"HOME": os.fspath(self.home)}, clear=False):
            with self.assertRaises(runner.BridgeFailure) as raised:
                runner.create_run()
        self.assertEqual(raised.exception.code, "ARTIFACT_ERROR")
        self.assertEqual(list(escape.iterdir()), [])

    def test_non_string_direct_mode_is_invalid_without_spawn(self) -> None:
        for mode in (None, [], {}, 1):
            with self.subTest(mode=mode):
                result = runner.execute(mode, {"root": os.fspath(self.root), "prompt": "Inspect."})
                self.assertEqual(result["outcome"], "error")
                self.assertEqual(result["code"], "INVALID_INPUT")
                self.assertIsNone(result["artifacts"])

    def test_late_stderr_overflow_is_private_and_typed(self) -> None:
        result = self.run_fake("stderr_late")
        self.assertEqual(result["outcome"], "error")
        self.assertEqual(result["code"], "OUTPUT_OVERFLOW")
        self.assertNotIn("e" * 256, json.dumps(result))
        self.assertTrue(Path(result["artifacts"]["stderr"]).exists())

    def test_disconnect_alias_cancels_and_reaps_the_child(self) -> None:
        token = runner.CancellationToken()
        holder: dict[str, object] = {}

        def call() -> None:
            holder["result"] = self.run_fake("timeout", token=token)

        thread = threading.Thread(target=call)
        thread.start()
        time.sleep(0.15)
        token.disconnect()
        # The production cleanup path may consume the full clipped five-second
        # protocol grace before TERM/KILL; leave a margin for scheduling.
        thread.join(6.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(holder["result"]["code"], "GROK_CANCELLED")

    def test_scaled_timeout_finishes_before_host_deadline(self) -> None:
        with mock.patch.object(runner, "MCP_TOOL_TIMEOUT_SEC", 0.5), mock.patch.object(
            runner, "DEFAULT_WALL_TIMEOUT_SEC", 0.2
        ), mock.patch.object(runner, "CLEANUP_RESERVE_SEC", 0.3
        ):
            started = time.monotonic()
            result = self.run_fake("timeout")
            elapsed = time.monotonic() - started
        self.assertLess(elapsed, 0.5)
        self.assertEqual(result["code"], "GROK_TIMEOUT")

    def test_review_root_rejects_missing_and_non_directory(self) -> None:
        with self.assertRaises(runner.BridgeFailure) as raised:
            runner.validate_review_root(self.home / "missing")
        self.assertEqual(raised.exception.code, "INVALID_ROOT")
        path = self.home / "not-directory"
        path.write_text("file\n", encoding="utf-8")
        with self.assertRaises(runner.BridgeFailure) as raised:
            runner.validate_review_root(path)
        self.assertEqual(raised.exception.code, "INVALID_ROOT")

    def test_linked_worktree_rejects_primary_checkout(self) -> None:
        with self.assertRaises(runner.BridgeFailure) as raised:
            runner.validate_linked_worktree(self.root)
        self.assertEqual(raised.exception.code, "INVALID_WORKTREE")

    def test_linked_worktree_rejects_bare_repository(self) -> None:
        bare = self.home / "bare"
        subprocess.run(["git", "init", "--bare", "-q", os.fspath(bare)], check=True)
        with self.assertRaises(runner.BridgeFailure) as raised:
            runner.validate_linked_worktree(bare)
        self.assertEqual(raised.exception.code, "INVALID_WORKTREE")

    def test_linked_worktree_rejects_subdirectory(self) -> None:
        nested = self.root / "nested"
        nested.mkdir()
        with self.assertRaises(runner.BridgeFailure) as raised:
            runner.validate_linked_worktree(nested)
        self.assertEqual(raised.exception.code, "INVALID_WORKTREE")

    def test_linked_worktree_rejects_malformed_git_control_file(self) -> None:
        malformed = self.home / "malformed"
        malformed.mkdir()
        (malformed / ".git").write_text("not a gitdir control file\n", encoding="utf-8")
        with self.assertRaises(runner.BridgeFailure) as raised:
            runner.validate_linked_worktree(malformed)
        self.assertEqual(raised.exception.code, "INVALID_WORKTREE")

    def test_linked_worktree_dirty_state_is_rejected_and_clean_state_restored(self) -> None:
        target = self.linked / "target.txt"
        target.write_text("dirty\n", encoding="utf-8")
        try:
            with self.assertRaises(runner.BridgeFailure) as raised:
                runner.validate_linked_worktree(self.linked)
            self.assertEqual(raised.exception.code, "INVALID_WORKTREE")
        finally:
            target.write_text("before\n", encoding="utf-8")
        self.assertEqual(runner.validate_linked_worktree(self.linked), self.linked.resolve())

    def test_malformed_status_record_is_a_typed_sandbox_error(self) -> None:
        with self.assertRaises(runner.BridgeFailure) as raised:
            runner._changed_files(b"malformed\x00")
        self.assertEqual(raised.exception.code, "ACP_SANDBOX_ERROR")

    def test_probe_selection_is_deterministic_by_raw_tracked_path_bytes(self) -> None:
        first = self.root / "00-probe.txt"
        first.write_text("first\n", encoding="utf-8")
        (self.root / "zz-probe.txt").write_text("last\n", encoding="utf-8")
        git(self.root, "add", "00-probe.txt", "zz-probe.txt")
        git(self.root, "commit", "-qm", "probe ordering")
        self.assertEqual(runner._capture_probe(self.root), first.resolve())

    def test_incomplete_rename_record_is_a_typed_sandbox_error(self) -> None:
        with self.assertRaises(runner.BridgeFailure) as raised:
            runner._changed_files(b"R  new-name.txt\x00")
        self.assertEqual(raised.exception.code, "ACP_SANDBOX_ERROR")


if __name__ == "__main__":
    unittest.main()
