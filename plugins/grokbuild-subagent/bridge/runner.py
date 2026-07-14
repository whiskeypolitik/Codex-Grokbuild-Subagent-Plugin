"""ACP-only Grok child runner with bounded validation and cleanup."""

from __future__ import annotations

import json
import ctypes
import os
import re
import signal
import stat
import subprocess
import tempfile
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Callable

from . import acp, sandbox_pid
from .contracts import (
    ACPCompletion,
    ACPTurn,
    BridgeFailure,
    ChangedFile,
    EventSummary,
    MAX_WRAPPED_PROMPT_BYTES,
    MAX_ROOT_BYTES,
    result_payload,
    build_prompt,
    parse_tool_input,
)


GROK_BIN = Path.home() / ".grok/bin/grok"
ACP_COMMAND = [str(GROK_BIN), "agent", "--no-leader", "--always-approve", "stdio"]
MCP_TOOL_TIMEOUT_SEC = 300
DEFAULT_WALL_TIMEOUT_SEC = 240
CLEANUP_RESERVE_SEC = 60
TERMINATION_GRACE_SEC = 5
GROK_FAIL_OPEN_WARNING = sandbox_pid.FAIL_OPEN_WARNING
SANDBOX_FILTER_PATH = 1
SANDBOX_CHECK_NO_REPORT = 1 << 30

_ARTIFACT_DIR_MODE = 0o700
_ARTIFACT_FILE_MODE = 0o600
SANDBOX_EXEC = Path("/usr/bin/sandbox-exec")
_SANDBOX_ROOT_PARAM = "GROKBUILD_REVIEW_ROOT"
_REVIEW_SEATBELT_PROFILE = (
    '(version 1) (allow default) '
    '(deny file-write* '
    '(subpath (param "GROKBUILD_REVIEW_ROOT")) '
    '(subpath (param "GROKBUILD_REVIEW_GIT_DIR")) '
    '(subpath (param "GROKBUILD_REVIEW_GIT_COMMON_DIR")) '
    '(with no-log))'
)
_SANDBOX_EXEC_PROFILE_LINES = (
    re.compile(rb"^sandbox-exec: sandbox_apply: .+$"),
    re.compile(rb"^sandbox-exec: profile compilation failed(?:: .*)?$"),
    re.compile(rb"^sandbox-exec: syntax error: .+$"),
    re.compile(rb"^sandbox-exec: unbound variable: .+$"),
    re.compile(rb"^sandbox-exec: invalid data type of path filter; expected pattern, got .+$"),
)
_SANDBOX_EXECVP_LINE = re.compile(rb"^sandbox-exec: execvp\(\) of '([^'\r\n]+)' failed(?:: .*)?$")
_RUNS_RELATIVE = Path("Library") / "Application Support" / "grokbuild-subagent" / "runs"
_PRE_RUN_FAILURE_CODES = frozenset({"INVALID_INPUT", "INVALID_ROOT", "INVALID_WORKTREE"})


def _failure(code: str, message: str = "") -> BridgeFailure:
    return BridgeFailure(code, message)


class CancellationToken:
    """Cancellation token shared by MCP and ACP lifecycle code."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._callbacks: list[Callable[[], Any]] = []

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def add_callback(self, callback: Callable[[], Any]) -> None:
        if not callable(callback):
            raise TypeError("cancellation callback must be callable")
        with self._lock:
            if not self._event.is_set():
                self._callbacks.append(callback)
                return
        try:
            callback()
        except Exception:
            pass

    register_callback = add_callback

    def cancel(self) -> None:
        with self._lock:
            if self._event.is_set():
                return
            self._event.set()
            callbacks = tuple(self._callbacks)
            self._callbacks.clear()
        for callback in callbacks:
            try:
                callback()
            except Exception:
                pass

    def disconnect(self) -> None:
        self.cancel()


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
        path = Path(raw_root).expanduser().resolve(strict=True)
    except BridgeFailure:
        raise
    except (OSError, RuntimeError, UnicodeError, ValueError) as exc:
        raise _failure(code, "root is not an existing directory") from exc
    if not path.is_dir():
        raise _failure(code, "root is not an existing directory")
    return path


def _sandbox_failure(error: sandbox_pid.SandboxError) -> BridgeFailure:
    code = error.code if error.code in {"INVALID_ROOT", "INVALID_WORKTREE", "ACP_SANDBOX_ERROR", "OUTPUT_OVERFLOW"} else "ACP_SANDBOX_ERROR"
    return _failure(code, "sandbox or bounded Git validation failed")


def _git_text(root: Path, *args: str, max_bytes: int = sandbox_pid.MAX_GIT_STATUS_BYTES) -> str:
    try:
        raw = sandbox_pid.run_bounded_git(root, *args, max_bytes=max_bytes)
    except sandbox_pid.SandboxError as error:
        raise _sandbox_failure(error) from error
    try:
        return raw.decode("utf-8").strip()
    except UnicodeDecodeError as exc:
        raise _failure("INVALID_WORKTREE", "Git output is not valid UTF-8") from exc


def validate_review_root(raw_root: Any) -> Path:
    """Require the canonical top level of a Git worktree."""

    root = _canonical_directory(raw_root, "INVALID_ROOT")
    try:
        return sandbox_pid.validate_git_root(root)
    except sandbox_pid.SandboxError as error:
        raise _sandbox_failure(error) from error


def validate_linked_worktree(raw_root: Any, *, deadline: float | None = None) -> Path:
    """Require a canonical, clean, linked worktree without mutation."""

    del deadline
    root = _canonical_directory(raw_root, "INVALID_WORKTREE")
    control = root / ".git"
    if not control.is_file() or control.is_symlink():
        raise _failure("INVALID_WORKTREE", "root is not a linked worktree")
    try:
        lines = control.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        raise _failure("INVALID_WORKTREE", "worktree control file is unreadable") from exc
    if len(lines) != 1 or not lines[0].startswith("gitdir:"):
        raise _failure("INVALID_WORKTREE", "worktree control file is malformed")
    target = Path(lines[0][len("gitdir:") :].strip())
    if not target:
        raise _failure("INVALID_WORKTREE", "worktree control target is missing")
    if not target.is_absolute():
        target = root / target
    try:
        target = target.resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        raise _failure("INVALID_WORKTREE", "worktree control target is missing") from exc
    if not target.is_dir():
        raise _failure("INVALID_WORKTREE", "worktree control target is not a directory")
    try:
        canonical = sandbox_pid.validate_git_root(root)
    except sandbox_pid.SandboxError as error:
        raise _sandbox_failure(error) from error
    if canonical != root:
        raise _failure("INVALID_WORKTREE", "root is not the worktree top level")
    if _git_text(root, "rev-parse", "--is-bare-repository") == "true":
        raise _failure("INVALID_WORKTREE", "bare repositories are not linked worktrees")
    common = Path(_git_text(root, "rev-parse", "--git-common-dir"))
    if not common.is_absolute():
        common = root / common
    try:
        common = common.resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        raise _failure("INVALID_WORKTREE", "Git common directory is invalid") from exc
    if not target.is_relative_to((common / "worktrees").resolve(strict=False)):
        raise _failure("INVALID_WORKTREE", "worktree control target is not linked")
    try:
        status = sandbox_pid.git_status(root)
    except sandbox_pid.SandboxError as error:
        raise _sandbox_failure(error) from error
    if status:
        raise _failure("INVALID_WORKTREE", "linked worktree is dirty")
    return root


def _command() -> list[str]:
    command = list(ACP_COMMAND)
    # Tests replace GROK_BIN with the fake peer while production retains the
    # exact ACP command literal above.
    if Path(command[0]) != Path(GROK_BIN):
        command[0] = str(GROK_BIN)
    return command


def _child_environment(mode: str) -> dict[str, str]:
    environment = dict(os.environ)
    environment["GROKBUILD_SUBAGENT_CHILD"] = "1"
    if mode == "review":
        environment["GROK_SANDBOX"] = "read-only"
    else:
        environment.pop("GROK_SANDBOX", None)
    return environment


def _artifact_root() -> Path:
    home_value = os.environ.get("HOME")
    try:
        home = Path(home_value).expanduser().resolve(strict=True) if home_value else Path.home().resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        raise _failure("ARTIFACT_ERROR", "HOME is invalid") from exc
    return home / _RUNS_RELATIVE


def _ensure_private_directory(path: Path) -> None:
    try:
        try:
            info = path.lstat()
        except FileNotFoundError:
            path.mkdir(mode=_ARTIFACT_DIR_MODE, parents=True)
            info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise _failure("ARTIFACT_ERROR", "private artifact directory is unsafe")
        path.chmod(_ARTIFACT_DIR_MODE)
    except BridgeFailure:
        raise
    except OSError as exc:
        raise _failure("ARTIFACT_ERROR", "private artifact directory could not be created") from exc


def create_run() -> Path:
    root = _artifact_root()
    current = root
    for _ in _RUNS_RELATIVE.parts:
        current = current.parent
    for component in _RUNS_RELATIVE.parts:
        current = current / component
        _ensure_private_directory(current)
    try:
        run_dir = Path(tempfile.mkdtemp(prefix="run-", dir=os.fspath(current)))
        run_dir.chmod(_ARTIFACT_DIR_MODE)
        if not run_dir.resolve(strict=True).is_relative_to(current.resolve(strict=True)):
            raise _failure("ARTIFACT_ERROR", "private run directory escaped its root")
        return run_dir
    except BridgeFailure:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise _failure("ARTIFACT_ERROR", "private run directory could not be created") from exc


def _artifact_paths(run_dir: Path) -> dict[str, str]:
    return {
        "run_dir": str(run_dir),
        "prompt": str(run_dir / "prompt.txt"),
        "transcript": str(run_dir / "transcript.ndjson"),
        "stderr": str(run_dir / "stderr.txt"),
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
        data = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise _failure("ARTIFACT_ERROR", "private artifact serialization failed") from exc
    _write_private(path, data)


def _capture_probe(root: Path) -> Path:
    try:
        return sandbox_pid.select_probe_file(root)
    except sandbox_pid.SandboxError as error:
        raise _sandbox_failure(error) from error


def _changed_files(raw: bytes) -> tuple[ChangedFile, ...]:
    records = raw.split(b"\x00")
    result: list[ChangedFile] = []
    index = 0
    while index < len(records):
        record = records[index]
        index += 1
        if not record:
            continue
        if len(record) < 3 or record[2:3] != b" ":
            raise _failure("ACP_SANDBOX_ERROR", "Git status record is malformed")
        code = record[:2]
        path_bytes = record[3:]
        try:
            path = os.fsdecode(path_bytes)
        except (UnicodeError, ValueError) as exc:
            raise _failure("ACP_SANDBOX_ERROR", "Git status path is invalid") from exc
        if code == b"??":
            kind = "untracked"
        elif b"R" in code:
            if index >= len(records) or not records[index]:
                raise _failure("ACP_SANDBOX_ERROR", "Git rename record is incomplete")
            try:
                os.fsdecode(records[index])
            except (UnicodeError, ValueError) as exc:
                raise _failure("ACP_SANDBOX_ERROR", "Git rename path is invalid") from exc
            index += 1
            kind = "renamed"
        elif b"A" in code:
            kind = "added"
        elif b"D" in code:
            kind = "deleted"
        else:
            kind = "modified"
        result.append(ChangedFile(path, kind))
        if len(result) > 1_024:
            raise _failure("OUTPUT_OVERFLOW", "changed file projection exceeds its bound")
    return tuple(result)


def _status_bytes(root: Path) -> bytes:
    try:
        return sandbox_pid.git_status(root)
    except sandbox_pid.SandboxError as error:
        raise _sandbox_failure(error) from error


def _new_probe() -> sandbox_pid.SandboxProbe:
    return sandbox_pid.SandboxProbe(sandbox_check=_platform_sandbox_check)


def _platform_sandbox_check(pid: int, operation: str, path: str) -> int:
    """Call macOS sandbox_check(pid, operation, flags, path)."""

    try:
        library = ctypes.CDLL("/usr/lib/libsandbox.1.dylib")
    except OSError:
        library = ctypes.CDLL(None)
    function = getattr(library, "sandbox_check", None)
    if function is None:
        raise OSError("sandbox_check is unavailable")
    function.restype = ctypes.c_int
    # Declare the fixed arguments and pass the variadic path as c_char_p;
    # otherwise ctypes can pass the vararg with the wrong ABI on arm64.
    function.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
    filter_type = SANDBOX_FILTER_PATH | SANDBOX_CHECK_NO_REPORT
    return int(function(int(pid), os.fsencode(operation), filter_type, ctypes.c_char_p(os.fsencode(path))))


def _git_control_paths(root: Path) -> tuple[Path, Path]:
    paths: list[Path] = []
    for argument in ("--git-dir", "--git-common-dir"):
        value = Path(_git_text(root, "rev-parse", argument))
        if not value.is_absolute():
            value = root / value
        try:
            paths.append(value.resolve(strict=True))
        except (OSError, RuntimeError, ValueError) as exc:
            raise _failure("ACP_SANDBOX_ERROR", "Git control directory is invalid") from exc
    return paths[0], paths[1]


def _sandbox_command(
    command: list[str],
    root: Path,
    mode: str,
    *,
    git_dirs: tuple[Path, Path] | None = None,
) -> list[str]:
    if mode != "review" or SANDBOX_EXEC is None:
        return list(command)
    git_dir, git_common_dir = git_dirs or _git_control_paths(root)
    return [
        os.fspath(SANDBOX_EXEC),
        "-D",
        f"{_SANDBOX_ROOT_PARAM}={os.fspath(root)}",
        "-D",
        f"GROKBUILD_REVIEW_GIT_DIR={os.fspath(git_dir)}",
        "-D",
        f"GROKBUILD_REVIEW_GIT_COMMON_DIR={os.fspath(git_common_dir)}",
        "-p",
        _REVIEW_SEATBELT_PROFILE,
        *command,
    ]


def _sandbox_wrapper_failed(transport: Any, expected_child: str | None = None) -> str | None:
    # A Grok process can write arbitrary stderr after it starts. Only classify
    # a deterministic sandbox-exec diagnostic that occurred before initialize.
    for raw in bytes(getattr(transport, "transcript", b"")).splitlines():
        try:
            message = json.loads(raw)
        except (UnicodeDecodeError, ValueError):
            continue
        if isinstance(message, dict) and message.get("id") == 1 and "result" in message:
            return None
    for line in bytes(getattr(transport, "stderr", b"")).splitlines():
        if any(pattern.fullmatch(line) for pattern in _SANDBOX_EXEC_PROFILE_LINES):
            return "ACP_SANDBOX_ERROR"
        match = _SANDBOX_EXECVP_LINE.fullmatch(line)
        if match is not None and expected_child is not None and match.group(1) == os.fsencode(expected_child):
            return "GROK_EXEC_ERROR"
    return None


def _spawn(
    command: list[str],
    root: Path,
    mode: str,
    *,
    environment: dict[str, str] | None = None,
) -> subprocess.Popen[bytes]:
    try:
        return subprocess.Popen(
            _sandbox_command(command, root, mode),
            shell=False,
            cwd=os.fspath(root),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            env=environment if environment is not None else _child_environment(mode),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise _failure("GROK_EXEC_ERROR", "ACP child could not be launched") from exc


def _map_acp_error(error: acp.ACPError) -> BridgeFailure:
    return _failure(error.code, "ACP child exchange failed")


def _write_run_artifacts(
    artifacts: dict[str, str],
    *,
    prompt: bytes,
    transport: Any | None,
    provenance: Mapping[str, Any],
    result: Mapping[str, Any] | None,
) -> None:
    _write_private(Path(artifacts["prompt"]), prompt)
    transcript = bytes(getattr(transport, "transcript", b"")) if transport is not None else b""
    stderr = bytes(getattr(transport, "stderr", b"")) if transport is not None else b""
    _write_private(Path(artifacts["transcript"]), transcript)
    _write_private(Path(artifacts["stderr"]), stderr)
    _write_json_private(Path(artifacts["provenance"]), provenance)
    if result is not None:
        _write_json_private(Path(artifacts["result"]), result)


def _completion(turn: ACPTurn, changed: tuple[ChangedFile, ...]) -> ACPCompletion:
    events = tuple(EventSummary(event.kind, event.status) for event in turn.event_summaries)
    return ACPCompletion(turn.stop_reason, turn.final_message, events, changed)


def execute(mode: str, tool_input: Any, cancellation: Any = None) -> dict[str, object]:
    """Run exactly one ACP child and return one typed public result."""

    started = time.monotonic()
    host_deadline = started + float(MCP_TOOL_TIMEOUT_SEC)
    child_deadline = min(started + float(DEFAULT_WALL_TIMEOUT_SEC), host_deadline - float(CLEANUP_RESERVE_SEC))
    run_dir: Path | None = None
    artifacts: dict[str, str] | None = None
    transport: Any | None = None
    root: Path | None = None
    prompt_bytes = b""
    provenance: dict[str, Any] = {"mode": mode}

    try:
        if not isinstance(mode, str) or mode not in {"review", "task"}:
            raise _failure("INVALID_INPUT", "mode must be review or task")
        parsed = parse_tool_input(tool_input.to_dict() if hasattr(tool_input, "to_dict") else tool_input)
        if mode == "review":
            root = validate_review_root(parsed.root)
            probe_file = _capture_probe(root)
            before_status = _status_bytes(root)
        else:
            root = validate_linked_worktree(parsed.root, deadline=child_deadline)
            probe_file = None
            before_status = None
        if cancellation is not None and bool(getattr(cancellation, "is_cancelled", lambda: False)()):
            raise _failure("GROK_CANCELLED", "run cancelled before launch")
        prompt_bytes = build_prompt(mode, parsed.prompt).encode("utf-8")
        if len(prompt_bytes) > MAX_WRAPPED_PROMPT_BYTES:
            raise _failure("INVALID_INPUT", "generated prompt exceeds its byte bound")
        run_dir = create_run()
        artifacts = _artifact_paths(run_dir)
        _write_private(Path(artifacts["prompt"]), prompt_bytes)
        child_environment = _child_environment(mode)
        if mode == "task":
            root = validate_linked_worktree(parsed.root, deadline=child_deadline)
        if time.monotonic() >= child_deadline:
            raise _failure("GROK_TIMEOUT", "child deadline expired before spawn")
        command = _command()
        provenance.update({"root": str(root), "command": command, "child_deadline": child_deadline, "host_deadline": host_deadline})
        process = _spawn(command, root, mode, environment=child_environment)
        try:
            process_group = os.getpgid(process.pid)
        except OSError:
            process_group = process.pid
        lifecycle = None
        if mode == "review":
            lifecycle = sandbox_pid.SandboxLifecycle(
                _new_probe(), pid=process.pid, root=root, existing_file=probe_file
            )
        transport = acp.SubprocessTransport(process)
        client = acp.ACPClient(
            transport=transport,
            process=process,
            root=str(root),
            deadline=child_deadline,
            host_deadline=host_deadline,
            cancellation=cancellation,
            stderr_path=Path(artifacts["stderr"]),
            sandbox_lifecycle=lifecycle,
        )
        try:
            turn = client.run(build_prompt(mode, parsed.prompt))
        except acp.ACPError as error:
            if mode == "review":
                wrapper_failure = _sandbox_wrapper_failed(transport, command[0])
                if wrapper_failure == "ACP_SANDBOX_ERROR":
                    raise _failure(wrapper_failure, "outer sandbox could not be applied") from error
                if wrapper_failure == "GROK_EXEC_ERROR":
                    raise _failure(wrapper_failure, "ACP child could not be launched") from error
                try:
                    sandbox_pid.reject_fail_open_warning(transport.stderr)
                except sandbox_pid.SandboxError as warning:
                    raise _sandbox_failure(warning) from warning
            raise _map_acp_error(error) from error
        if mode == "review":
            wrapper_failure = _sandbox_wrapper_failed(transport, command[0])
            if wrapper_failure == "ACP_SANDBOX_ERROR":
                raise _failure(wrapper_failure, "outer sandbox could not be applied")
            if wrapper_failure == "GROK_EXEC_ERROR":
                raise _failure(wrapper_failure, "ACP child could not be launched")
            try:
                sandbox_pid.reject_fail_open_warning(transport.stderr)
            except sandbox_pid.SandboxError as warning:
                raise _sandbox_failure(warning) from warning
        if mode == "review":
            after_status = _status_bytes(root)
            if after_status != before_status:
                raise _failure("ACP_SANDBOX_ERROR", "review worktree status changed")
            changed = ()
        else:
            changed = _changed_files(_status_bytes(root))
        completion = _completion(turn, changed)
        public = result_payload("ok", None, completion, artifacts)
        _write_run_artifacts(artifacts, prompt=prompt_bytes, transport=transport, provenance=provenance, result=public)
        return public
    except BridgeFailure as failure:
        public = result_payload("error", failure.code, None, artifacts)
        if artifacts is not None:
            try:
                _write_run_artifacts(
                    artifacts,
                    prompt=prompt_bytes,
                    transport=transport,
                    provenance=provenance,
                    result=public,
                )
            except BridgeFailure:
                return result_payload("error", "ARTIFACT_ERROR", None, None)
        return public
    except sandbox_pid.SandboxError as error:
        mapped = _sandbox_failure(error)
        public = result_payload("error", mapped.code, None, artifacts)
        return public
    except Exception:
        return result_payload("error", "ARTIFACT_ERROR", None, artifacts)
    finally:
        # ACPClient owns all child/process-group cleanup. This fallback only
        # handles launch failures before the client exists.
        process_value = locals().get("process")
        if process_value is not None and transport is None:
            try:
                os.killpg(os.getpgid(process_value.pid), signal.SIGKILL)
            except (OSError, AttributeError):
                pass
            try:
                process_value.wait(timeout=max(0.0, host_deadline - time.monotonic()))
            except (OSError, subprocess.TimeoutExpired):
                pass


__all__ = [
    "ACP_COMMAND",
    "ACPCompletion",
    "CancellationToken",
    "CLEANUP_RESERVE_SEC",
    "DEFAULT_WALL_TIMEOUT_SEC",
    "GROK_BIN",
    "GROK_FAIL_OPEN_WARNING",
    "MCP_TOOL_TIMEOUT_SEC",
    "TERMINATION_GRACE_SEC",
    "build_prompt",
    "create_run",
    "execute",
    "result_payload",
    "validate_linked_worktree",
    "validate_review_root",
]
