"""Bounded, dependency-free GrokBuild child runner.

The runner owns only validation, private run artifacts, and one fresh Grok
process.  MCP protocol handling belongs to the server task.
"""

from __future__ import annotations

import errno
import json
import os
import signal
import stat
import subprocess
import tempfile
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .contracts import (
    MAX_ROOT_BYTES,
    MAX_PROMPT_BYTES,
    MAX_STDERR_BYTES,
    MAX_STDOUT_BYTES,
    BridgeFailure,
    Report,
    build_prompt,
    parse_report,
    parse_tool_input,
    result_payload,
)


GROK_BIN = Path("/Users/andrewgordon/.grok/bin/grok")
MCP_TOOL_TIMEOUT_SEC = 300
DEFAULT_WALL_TIMEOUT_SEC = 240
CLEANUP_RESERVE_SEC = 60
TERMINATION_GRACE_SEC = 5
GROK_FAIL_OPEN_WARNING = "Sandbox could not be applied, continuing without sandbox"

_VERSION_TIMEOUT_SEC = 10
_STREAM_CHUNK_BYTES = 65536
_ARTIFACT_DIR_MODE = 0o700
_ARTIFACT_FILE_MODE = 0o600
_RUNS_RELATIVE = Path("Library") / "Application Support" / "grokbuild-subagent" / "runs"
_PRE_RUN_FAILURE_CODES = frozenset({"INVALID_INPUT", "INVALID_ROOT", "INVALID_WORKTREE"})


def _failure(code: str, message: str = "") -> BridgeFailure:
    return BridgeFailure(code, message)


def _canonical_directory(raw_root: Any, code: str) -> Path:
    if isinstance(raw_root, os.PathLike):
        raw_root = os.fspath(raw_root)
    if not isinstance(raw_root, str) or not raw_root:
        raise _failure(code, "root must be a non-empty path")
    if "\x00" in raw_root:
        raise _failure(code, "root must not contain NUL")
    try:
        if len(raw_root.encode("utf-8")) > MAX_ROOT_BYTES:
            raise _failure(code, "root exceeds its byte bound")
    except UnicodeEncodeError as exc:
        raise _failure(code, "root is not valid UTF-8") from exc
    try:
        path = Path(raw_root).expanduser().resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        raise _failure(code, "root is not an existing directory") from exc
    if not path.is_dir():
        raise _failure(code, "root is not an existing directory")
    return path


def validate_review_root(raw_root: Any) -> Path:
    """Return a canonical existing directory for read-only review."""

    return _canonical_directory(raw_root, "INVALID_ROOT")


def _git_output(root: Path, *args: str, deadline: float | None = None) -> str:
    timeout = 10.0
    if deadline is not None:
        timeout = min(timeout, max(0.0, deadline - time.monotonic()))
        if timeout <= 0:
            raise _failure("GROK_TIMEOUT", "MCP tool budget expired during worktree validation")
    try:
        completed = subprocess.run(
            ["git", "-C", str(root), *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            check=False,
            timeout=timeout,
            text=True,
        )
    except subprocess.TimeoutExpired as exc:
        if deadline is not None and time.monotonic() >= deadline:
            raise _failure("GROK_TIMEOUT", "MCP tool budget expired during worktree validation") from exc
        raise _failure("INVALID_WORKTREE", "git worktree validation timed out") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise _failure("INVALID_WORKTREE", "git worktree validation failed") from exc
    if completed.returncode != 0:
        raise _failure("INVALID_WORKTREE", "git worktree validation failed")
    return completed.stdout.strip()


def validate_linked_worktree(raw_root: Any, *, deadline: float | None = None) -> Path:
    """Validate a canonical, clean, linked Git worktree without mutation."""

    root = _canonical_directory(raw_root, "INVALID_WORKTREE")
    control = root / ".git"
    if control.is_dir() or not control.is_file():
        raise _failure("INVALID_WORKTREE", "root is not a linked worktree")
    try:
        control_text = control.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise _failure("INVALID_WORKTREE", "worktree control file is unreadable") from exc
    control_lines = control_text.splitlines()
    if not control_lines or any(line.strip() for line in control_lines[1:]):
        raise _failure("INVALID_WORKTREE", "worktree control file is malformed")
    first_line = control_lines[0]
    if not first_line.startswith("gitdir:"):
        raise _failure("INVALID_WORKTREE", "worktree control file is malformed")
    target_text = first_line[len("gitdir:") :].strip()
    if not target_text:
        raise _failure("INVALID_WORKTREE", "worktree control file is malformed")
    target_path = Path(target_text)
    if not target_path.is_absolute():
        target_path = root / target_path
    try:
        target_path = target_path.resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        raise _failure("INVALID_WORKTREE", "worktree control target is missing") from exc
    if not target_path.is_dir():
        raise _failure("INVALID_WORKTREE", "worktree control target is not a directory")

    show_top = _git_output(root, "rev-parse", "--show-toplevel", deadline=deadline)
    try:
        if Path(show_top).resolve(strict=True) != root:
            raise _failure("INVALID_WORKTREE", "root is not the worktree top level")
    except (OSError, RuntimeError, ValueError) as exc:
        raise _failure("INVALID_WORKTREE", "worktree top level is invalid") from exc
    if _git_output(root, "rev-parse", "--is-inside-work-tree", deadline=deadline) != "true":
        raise _failure("INVALID_WORKTREE", "root is not inside a worktree")
    if _git_output(root, "rev-parse", "--is-bare-repository", deadline=deadline) == "true":
        raise _failure("INVALID_WORKTREE", "bare repositories are not linked worktrees")
    common_text = _git_output(root, "rev-parse", "--git-common-dir", deadline=deadline)
    try:
        common_dir = Path(common_text).expanduser()
        if not common_dir.is_absolute():
            common_dir = root / common_dir
        common_dir = common_dir.resolve(strict=True)
        worktrees_dir = (common_dir / "worktrees").resolve(strict=False)
        if not target_path.is_relative_to(worktrees_dir):
            raise _failure("INVALID_WORKTREE", "worktree control target is not linked")
    except (OSError, RuntimeError, ValueError) as exc:
        if isinstance(exc, BridgeFailure):
            raise
        raise _failure("INVALID_WORKTREE", "linked worktree metadata is invalid") from exc
    status = _git_output(
        root,
        "status",
        "--porcelain=v1",
        "--untracked-files=all",
        deadline=deadline,
    )
    if status:
        raise _failure("INVALID_WORKTREE", "linked worktree is dirty")
    return root


def _canonical_path(value: Any) -> Path:
    try:
        path = Path(value).expanduser()
        return path.resolve(strict=False)
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        raise _failure("INVALID_INPUT", "path is invalid") from exc


def grok_argv(mode: str, prompt_path: Any, root: Any) -> list[str]:
    """Construct the complete, deterministic top-level Grok argv."""

    if not isinstance(mode, str) or mode not in {"review", "task"}:
        raise _failure("INVALID_INPUT", "mode must be review or task")
    canonical_root = _canonical_path(root)
    canonical_prompt = _canonical_path(prompt_path)
    common = [
        str(Path(GROK_BIN)),
        "--cwd",
        str(canonical_root),
        "--prompt-file",
        str(canonical_prompt),
        "--output-format",
        "plain",
    ]
    if mode == "review":
        return common + ["--sandbox", "read-only"]
    return common + ["--sandbox", "workspace", "--always-approve"]


class CancellationToken:
    """Cancellation lifecycle token that can terminate a registered group."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._process_group: int | None = None

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def register_process_group(self, process_group: int) -> None:
        with self._lock:
            self._process_group = int(process_group)
            should_terminate = self._event.is_set()
        if should_terminate:
            _signal_process_group(int(process_group), signal.SIGTERM)

    def register(self, process_or_group: Any) -> None:
        if isinstance(process_or_group, int):
            group = process_or_group
        else:
            group = getattr(process_or_group, "pid", None)
            if group is None:
                raise ValueError("process must expose pid")
            try:
                group = os.getpgid(int(group))
            except OSError:
                group = int(group)
        self.register_process_group(int(group))

    register_process = register

    def clear_process_group(self, process_group: int | None = None) -> None:
        with self._lock:
            if process_group is None or self._process_group == int(process_group):
                self._process_group = None

    clear = clear_process_group

    def cancel(self) -> None:
        self._event.set()
        with self._lock:
            group = self._process_group
        if group is not None:
            _signal_process_group(group, signal.SIGTERM)

    def disconnect(self) -> None:
        self.cancel()


def _is_cancelled(cancellation: Any) -> bool:
    if cancellation is None:
        return False
    if isinstance(cancellation, bool):
        return cancellation
    for name in ("is_cancelled", "is_set"):
        candidate = getattr(cancellation, name, None)
        if callable(candidate):
            try:
                return bool(candidate())
            except Exception:
                return True
    candidate = getattr(cancellation, "cancelled", None)
    if callable(candidate):
        try:
            return bool(candidate())
        except Exception:
            return True
    if candidate is not None:
        return bool(candidate)
    if callable(cancellation):
        try:
            return bool(cancellation())
        except Exception:
            return True
    return False


def _signal_process_group(process_group: int, signum: int) -> None:
    try:
        os.killpg(int(process_group), signum)
    except OSError as exc:
        if exc.errno == errno.ESRCH:
            return
        try:
            os.kill(int(process_group), signum)
        except (OSError, ProcessLookupError):
            pass


def _process_group_alive(process_group: int) -> bool:
    """Probe group liveness without relying on the leader's Popen state."""

    try:
        os.killpg(int(process_group), 0)
    except OSError as exc:
        if exc.errno == errno.ESRCH:
            return False
        # EPERM and other probe failures are conservatively treated as live;
        # the caller owns this freshly-created process group.
        return True
    return True


def _terminate_process(
    process: Any,
    *,
    budget_sec: float | None = None,
    process_group: int | None = None,
) -> None:
    """Terminate the fresh process group, reap the leader, and return bounded."""

    budget = CLEANUP_RESERVE_SEC if budget_sec is None else max(0.0, float(budget_sec))
    started = time.monotonic()
    if process_group is None:
        try:
            group = os.getpgid(int(process.pid))
        except (OSError, TypeError, ValueError):
            group = int(getattr(process, "pid", 0) or 0)
    else:
        group = int(process_group)
    if group:
        _signal_process_group(group, signal.SIGTERM if budget > 0 else signal.SIGKILL)
    if budget <= 0:
        try:
            process.wait(timeout=0)
        except (OSError, subprocess.TimeoutExpired):
            pass
        return
    grace = min(float(TERMINATION_GRACE_SEC), budget * 0.5)
    while process.poll() is None and time.monotonic() - started < grace:
        time.sleep(0.005)
    if group and _process_group_alive(group):
        _signal_process_group(group, signal.SIGKILL)
    remaining = max(0.0, budget - (time.monotonic() - started))
    try:
        process.wait(timeout=remaining)
    except (OSError, subprocess.TimeoutExpired):
        try:
            process.kill()
        except (OSError, AttributeError):
            pass
        try:
            process.wait(timeout=max(0.0, min(remaining, 0.25)))
        except (OSError, subprocess.TimeoutExpired):
            pass


def _artifact_root() -> Path:
    home = os.environ.get("HOME")
    if home:
        return Path(home).expanduser().resolve(strict=True) / _RUNS_RELATIVE
    return Path.home().resolve(strict=True) / _RUNS_RELATIVE


def _ensure_private_directory(path: Path, *, private: bool) -> None:
    try:
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            path.mkdir(mode=_ARTIFACT_DIR_MODE)
            mode = path.lstat().st_mode
        if stat.S_ISLNK(mode) or not stat.S_ISDIR(mode):
            raise _failure("ARTIFACT_ERROR", "private artifact root must not contain symlinks")
        if private:
            path.chmod(_ARTIFACT_DIR_MODE)
    except BridgeFailure:
        raise
    except OSError as exc:
        raise _failure("ARTIFACT_ERROR", "private run artifacts could not be created") from exc


def create_run() -> Path:
    """Create one private run directory below the user artifact root."""

    try:
        root = _artifact_root()
        home = root
        for _ in _RUNS_RELATIVE.parts:
            home = home.parent
        current = home
        for component in _RUNS_RELATIVE.parts:
            current = current / component
            _ensure_private_directory(current, private=component == _RUNS_RELATIVE.parts[-1])
        root = current
        physical_root = root.resolve(strict=True)
        if not physical_root.is_relative_to(home.resolve(strict=True)):
            raise _failure("ARTIFACT_ERROR", "private artifact root escaped HOME")
        run_dir = Path(tempfile.mkdtemp(prefix="run-", dir=str(root)))
        run_dir.chmod(_ARTIFACT_DIR_MODE)
        if not run_dir.resolve(strict=True).is_relative_to(physical_root):
            raise _failure("ARTIFACT_ERROR", "private run directory escaped its root")
        return run_dir
    except BridgeFailure:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise _failure("ARTIFACT_ERROR", "private run artifacts could not be created") from exc


def _artifact_paths(run_dir: Path) -> dict[str, str]:
    return {
        "run_dir": str(run_dir),
        "prompt": str(run_dir / "prompt.txt"),
        "stdout": str(run_dir / "stdout.bin"),
        "stderr": str(run_dir / "stderr.bin"),
        "provenance": str(run_dir / "provenance.json"),
        "result": str(run_dir / "result.json"),
    }


def _write_private(path: Path, data: bytes) -> None:
    try:
        with path.open("wb") as handle:
            handle.write(data)
        path.chmod(_ARTIFACT_FILE_MODE)
    except OSError as exc:
        raise _failure("ARTIFACT_ERROR", "private artifact write failed") from exc


def _write_json_private(path: Path, value: Mapping[str, Any]) -> None:
    try:
        encoded = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise _failure("ARTIFACT_ERROR", "private artifact serialization failed") from exc
    _write_private(path, encoded)


def _probe_version(*, deadline: float | None = None) -> str:
    binary = Path(GROK_BIN)
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise _failure("GROK_EXEC_ERROR", "fixed Grok executable is unavailable")
    timeout = float(_VERSION_TIMEOUT_SEC)
    if deadline is not None:
        timeout = min(timeout, max(0.0, deadline - time.monotonic()))
        if timeout <= 0:
            raise _failure("GROK_TIMEOUT", "MCP tool budget expired during version probe")

    started = time.monotonic()
    probe_deadline = started + timeout
    cleanup_deadline = deadline if deadline is not None else probe_deadline + CLEANUP_RESERVE_SEC
    try:
        process = subprocess.Popen(
            [str(binary), "--version"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            start_new_session=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise _failure("GROK_EXEC_ERROR", "fixed Grok version probe failed") from exc

    try:
        process_group = os.getpgid(process.pid)
    except OSError:
        process_group = process.pid
    stdout_data = bytearray()
    stderr_data = bytearray()
    stdout_overflow = threading.Event()
    stderr_overflow = threading.Event()
    readers = [
        threading.Thread(
            target=_read_stream,
            args=(process.stdout, MAX_STDOUT_BYTES, stdout_data, stdout_overflow),
            daemon=True,
        ),
        threading.Thread(
            target=_read_stream,
            args=(process.stderr, MAX_STDERR_BYTES, stderr_data, stderr_overflow),
            daemon=True,
        ),
    ]
    for reader in readers:
        reader.start()

    lifecycle_code: str | None = None
    try:
        while process.poll() is None:
            if stdout_overflow.is_set() or stderr_overflow.is_set():
                lifecycle_code = "GROK_EXEC_ERROR"
                break
            now = time.monotonic()
            if now >= probe_deadline:
                lifecycle_code = "GROK_TIMEOUT"
                break
            time.sleep(0.005)
        if lifecycle_code is not None and process.poll() is None:
            remaining = max(0.0, cleanup_deadline - time.monotonic())
            _terminate_process(process, budget_sec=remaining, process_group=process_group)
        else:
            try:
                process.wait(timeout=max(0.0, cleanup_deadline - time.monotonic()))
            except (OSError, subprocess.TimeoutExpired):
                lifecycle_code = lifecycle_code or "GROK_EXEC_ERROR"
                _terminate_process(
                    process,
                    budget_sec=max(0.0, cleanup_deadline - time.monotonic()),
                    process_group=process_group,
                )
    finally:
        for reader in readers:
            reader.join(timeout=max(0.0, min(cleanup_deadline, time.monotonic() + TERMINATION_GRACE_SEC) - time.monotonic()))
        for stream in (getattr(process, "stdout", None), getattr(process, "stderr", None)):
            try:
                if stream is not None:
                    stream.close()
            except (OSError, ValueError):
                pass
        for reader in readers:
            if reader.is_alive():
                lifecycle_code = lifecycle_code or "GROK_EXEC_ERROR"

    if lifecycle_code == "GROK_TIMEOUT":
        if deadline is not None and time.monotonic() >= deadline:
            raise _failure("GROK_TIMEOUT", "MCP tool budget expired during version probe")
        raise _failure("GROK_EXEC_ERROR", "fixed Grok version probe timed out")
    if lifecycle_code is not None or stdout_overflow.is_set() or stderr_overflow.is_set():
        raise _failure("GROK_EXEC_ERROR", "fixed Grok version probe output exceeded its bound")
    if process.returncode != 0:
        raise _failure("GROK_EXEC_ERROR", "fixed Grok version probe failed")
    raw = bytes(stdout_data)
    if isinstance(raw, str):
        version = raw.strip()
    else:
        try:
            version = raw.decode("utf-8").strip()
        except UnicodeDecodeError as exc:
            raise _failure("GROK_EXEC_ERROR", "Grok version response is not valid UTF-8") from exc
    if not version:
        raise _failure("GROK_EXEC_ERROR", "Grok version response is empty")
    return version[:4096]


def _read_stream(stream: Any, maximum: int, target: bytearray, overflow: threading.Event) -> None:
    try:
        while True:
            chunk = stream.read(_STREAM_CHUNK_BYTES)
            if not chunk:
                break
            remaining = maximum + 1 - len(target)
            if remaining > 0:
                target.extend(bytes(chunk)[:remaining])
            if len(target) > maximum:
                overflow.set()
                break
    except (OSError, ValueError):
        return


def _run_child(
    argv: list[str],
    root: Path,
    cancellation: Any,
    *,
    child_deadline: float | None = None,
    host_deadline: float | None = None,
) -> tuple[bytes, bytes, int | None, str | None]:
    try:
        process = subprocess.Popen(
            argv,
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(root),
            start_new_session=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise _failure("GROK_EXEC_ERROR", "Grok child could not be launched") from exc

    try:
        process_group = os.getpgid(process.pid)
    except OSError:
        process_group = process.pid

    if isinstance(cancellation, CancellationToken):
        cancellation.register_process_group(process_group)
    else:
        register = getattr(cancellation, "register_process_group", None)
        if callable(register):
            register(process_group)

    stdout_data = bytearray()
    stderr_data = bytearray()
    stdout_overflow = threading.Event()
    stderr_overflow = threading.Event()
    readers = [
        threading.Thread(
            target=_read_stream,
            args=(process.stdout, MAX_STDOUT_BYTES, stdout_data, stdout_overflow),
            daemon=True,
        ),
        threading.Thread(
            target=_read_stream,
            args=(process.stderr, MAX_STDERR_BYTES, stderr_data, stderr_overflow),
            daemon=True,
        ),
    ]
    for reader in readers:
        reader.start()

    started = time.monotonic()
    if child_deadline is None:
        child_deadline = started + float(DEFAULT_WALL_TIMEOUT_SEC)
    if host_deadline is None:
        host_deadline = child_deadline + float(CLEANUP_RESERVE_SEC)
    cleanup_deadline = host_deadline
    lifecycle_code: str | None = None
    termination_started = False

    def terminate_once() -> None:
        nonlocal termination_started
        if termination_started:
            return
        termination_started = True
        remaining = max(0.0, cleanup_deadline - time.monotonic())
        _terminate_process(process, budget_sec=remaining, process_group=process_group)

    try:
        while process.poll() is None:
            if _is_cancelled(cancellation):
                lifecycle_code = "GROK_CANCELLED"
                break
            if stdout_overflow.is_set() or stderr_overflow.is_set():
                lifecycle_code = "GROK_REPORT_ERROR"
                break
            now = time.monotonic()
            if now >= child_deadline or now >= cleanup_deadline:
                lifecycle_code = "GROK_TIMEOUT"
                break
            time.sleep(0.005)
        if lifecycle_code is None:
            if _is_cancelled(cancellation):
                lifecycle_code = "GROK_CANCELLED"
            elif stdout_overflow.is_set() or stderr_overflow.is_set():
                lifecycle_code = "GROK_REPORT_ERROR"
        if lifecycle_code is not None:
            terminate_once()
        try:
            remaining = max(0.0, cleanup_deadline - time.monotonic())
            process.wait(timeout=remaining)
        except (OSError, subprocess.TimeoutExpired):
            try:
                process.kill()
            except (OSError, AttributeError):
                pass
            try:
                process.wait(timeout=0)
            except (OSError, subprocess.TimeoutExpired):
                pass
    finally:
        if isinstance(cancellation, CancellationToken):
            cancellation.clear_process_group()
        else:
            clear = getattr(cancellation, "clear_process_group", None)
            if callable(clear):
                try:
                    clear()
                except Exception:
                    pass
        for reader in readers:
            reader.join(timeout=max(0.0, cleanup_deadline - time.monotonic()))
        for stream in (getattr(process, "stdout", None), getattr(process, "stderr", None)):
            try:
                if stream is not None:
                    stream.close()
            except (OSError, ValueError):
                pass
        for reader in readers:
            if reader.is_alive():
                reader.join(timeout=max(0.0, cleanup_deadline - time.monotonic()))

    # Reader threads can observe a final oversized chunk after the process has
    # exited and after the main polling loop's last overflow check.  Classify
    # only after the bounded join/drain so an oversized stream cannot succeed.
    if lifecycle_code is None:
        if _is_cancelled(cancellation):
            lifecycle_code = "GROK_CANCELLED"
        elif stdout_overflow.is_set() or stderr_overflow.is_set():
            lifecycle_code = "GROK_REPORT_ERROR"

    return bytes(stdout_data[:MAX_STDOUT_BYTES]), bytes(stderr_data[:MAX_STDERR_BYTES]), process.poll(), lifecycle_code


def _normalise_input(tool_input: Any) -> Any:
    if hasattr(tool_input, "to_dict") and callable(tool_input.to_dict):
        return tool_input.to_dict()
    return tool_input


def _result_with_artifacts(
    outcome: str,
    code: str | None,
    report: Report | None,
    artifacts: dict[str, str] | None,
) -> dict[str, Any]:
    return result_payload(outcome, code, report, artifacts)


def _finalize_run(
    stdout: bytes,
    stderr: bytes,
    returncode: int | None,
    lifecycle_code: str | None,
    artifacts: dict[str, str],
    provenance: Mapping[str, Any],
    abort: threading.Event,
) -> dict[str, Any] | None:
    """Write private child artifacts and serialize one typed result."""

    provenance_path = Path(artifacts["provenance"])
    if not provenance_path.exists():
        _write_json_private(provenance_path, provenance)
    if abort.is_set():
        return None
    _write_private(Path(artifacts["stdout"]), stdout[:MAX_STDOUT_BYTES])
    if abort.is_set():
        return None
    _write_private(Path(artifacts["stderr"]), stderr[:MAX_STDERR_BYTES])
    if abort.is_set():
        return None

    code = lifecycle_code
    report: Report | None = None
    if code is None:
        if GROK_FAIL_OPEN_WARNING.encode("utf-8") in stderr:
            code = "GROK_SANDBOX_ERROR"
        elif returncode not in (0, None):
            code = "GROK_EXIT_ERROR"
        else:
            try:
                report = parse_report(stdout)
            except BridgeFailure as failure:
                code = failure.code

    result = (
        _result_with_artifacts("error", code, None, artifacts)
        if code is not None
        else _result_with_artifacts("ok", None, report, artifacts)
    )
    if abort.is_set():
        return None
    _write_json_private(Path(artifacts["result"]), result)
    return result


def _bounded_finalize(
    stdout: bytes,
    stderr: bytes,
    returncode: int | None,
    lifecycle_code: str | None,
    artifacts: dict[str, str],
    provenance: Mapping[str, Any],
    *,
    deadline: float,
    fallback_code: str | None,
) -> dict[str, Any]:
    """Bound final artifact/result work by the active host deadline."""

    # Leave a small scheduling margin so the caller returns before the host
    # deadline, rather than at it.
    remaining = deadline - time.monotonic() - 0.02
    if remaining <= 0:
        raise _failure(fallback_code or "ARTIFACT_ERROR", "artifact finalization exceeded the MCP deadline")
    holder: dict[str, Any] = {}
    abort = threading.Event()

    def finalize() -> None:
        try:
            holder["result"] = _finalize_run(
                stdout,
                stderr,
                returncode,
                lifecycle_code,
                artifacts,
                provenance,
                abort,
            )
        except BaseException as exc:  # propagate typed failures to the caller
            holder["error"] = exc

    thread = threading.Thread(target=finalize, name="grokbuild-finalize", daemon=True)
    thread.start()
    thread.join(timeout=remaining)
    if thread.is_alive():
        abort.set()
        raise _failure(fallback_code or "ARTIFACT_ERROR", "artifact finalization exceeded the MCP deadline")
    error = holder.get("error")
    if isinstance(error, BridgeFailure):
        raise error
    if error is not None:
        raise _failure("ARTIFACT_ERROR", "artifact finalization failed")
    result = holder.get("result")
    if not isinstance(result, dict):
        raise _failure(fallback_code or "ARTIFACT_ERROR", "artifact finalization did not produce a result")
    return result


def _build_prompt_bytes(mode: str, user_prompt: str) -> bytes:
    """Build the final prompt and bound it to input bytes plus fixed wrapper bytes."""

    prompt_bytes = build_prompt(mode, user_prompt).encode("utf-8")
    user_prompt_bytes = user_prompt.encode("utf-8")
    wrapper_bytes = len(prompt_bytes) - len(user_prompt_bytes)
    generated_prompt_limit = MAX_PROMPT_BYTES + wrapper_bytes
    if len(prompt_bytes) > generated_prompt_limit:
        raise _failure("INVALID_INPUT", "generated prompt exceeds its byte bound")
    return prompt_bytes


def _require_budget(deadline: float, message: str) -> None:
    if time.monotonic() >= deadline:
        raise _failure("GROK_TIMEOUT", message)


def execute(mode: str, tool_input: Any, cancellation: Any = None) -> dict[str, object]:
    """Validate, launch, bound, reap, and serialize one Grok child run."""

    started = time.monotonic()
    host_deadline = started + float(MCP_TOOL_TIMEOUT_SEC)
    child_deadline = min(
        started + float(DEFAULT_WALL_TIMEOUT_SEC),
        host_deadline - float(CLEANUP_RESERVE_SEC),
    )
    run_dir: Path | None = None
    artifacts: dict[str, str] | None = None
    version: str | None = None
    root: Path | None = None
    prompt_path: Path | None = None
    argv: list[str] | None = None
    stdout = b""
    stderr = b""
    finalization_started = False
    try:
        if not isinstance(mode, str) or mode not in {"review", "task"}:
            raise _failure("INVALID_INPUT", "mode must be review or task")
        parsed = parse_tool_input(_normalise_input(tool_input))
        if mode == "review":
            root = validate_review_root(parsed.root)
        else:
            root = validate_linked_worktree(parsed.root, deadline=host_deadline)
        _require_budget(host_deadline, "MCP tool budget expired during root validation")
        if _is_cancelled(cancellation):
            raise _failure("GROK_CANCELLED", "run cancelled before launch")

        prompt_bytes = _build_prompt_bytes(mode, parsed.prompt)
        run_dir = create_run()
        artifacts = _artifact_paths(run_dir)
        prompt_path = Path(artifacts["prompt"])
        _write_private(prompt_path, prompt_bytes)

        _require_budget(host_deadline, "MCP tool budget expired before version probe")
        version = _probe_version(deadline=host_deadline)
        _require_budget(host_deadline, "MCP tool budget expired during version probe")
        if mode == "task":
            # Coordinator selected the worktree; repeat the read-only check at
            # the last possible point before the child launch.
            root = validate_linked_worktree(parsed.root, deadline=child_deadline)
        _require_budget(child_deadline, "MCP tool budget expired before Grok launch")
        argv = grok_argv(mode, prompt_path, root)
        _write_json_private(
            Path(artifacts["provenance"]),
            {
                "root": str(root),
                "prompt_path": str(prompt_path),
                "argv": argv,
                "version": version,
            },
        )
        _require_budget(child_deadline, "MCP tool budget expired before Grok launch")
        stdout, stderr, returncode, lifecycle_code = _run_child(
            argv,
            root,
            cancellation,
            child_deadline=child_deadline,
            host_deadline=host_deadline,
        )
        finalization_started = True
        provenance = {
            "root": str(root) if root is not None else None,
            "prompt_path": str(prompt_path) if prompt_path is not None else None,
            "argv": argv,
            "version": version,
        }
        return _bounded_finalize(
            stdout,
            stderr,
            returncode,
            lifecycle_code,
            artifacts,
            provenance,
            deadline=host_deadline,
            fallback_code=lifecycle_code,
        )
    except BridgeFailure as failure:
        safe_artifacts = (
            None if failure.code in _PRE_RUN_FAILURE_CODES else artifacts
        )
        if artifacts is not None and not finalization_started:
            finalization_started = True
            provenance = {
                "root": str(root) if root is not None else None,
                "prompt_path": str(prompt_path) if prompt_path is not None else None,
                "argv": argv,
                "version": version,
            }
            try:
                return _bounded_finalize(
                    stdout,
                    stderr,
                    None,
                    failure.code,
                    artifacts,
                    provenance,
                    deadline=host_deadline,
                    fallback_code=failure.code,
                )
            except BridgeFailure as finalization_failure:
                failure = finalization_failure
        try:
            result = _result_with_artifacts("error", failure.code, None, safe_artifacts)
        except BridgeFailure:
            result = _result_with_artifacts("error", "ARTIFACT_ERROR", None, None)
        return result
    except Exception:
        return _result_with_artifacts("error", "ARTIFACT_ERROR", None, artifacts)


__all__ = [
    "CLEANUP_RESERVE_SEC",
    "CancellationToken",
    "DEFAULT_WALL_TIMEOUT_SEC",
    "GROK_BIN",
    "GROK_FAIL_OPEN_WARNING",
    "MCP_TOOL_TIMEOUT_SEC",
    "TERMINATION_GRACE_SEC",
    "BridgeFailure",
    "create_run",
    "execute",
    "grok_argv",
    "validate_linked_worktree",
    "validate_review_root",
]
