"""Canonical Git-root and same-PID filesystem sandbox helpers.

The actual sandbox SPI is injected in tests and by the later runner gate.  No
host identity or executable fingerprint is used here.
"""

from __future__ import annotations

import os
import selectors
import signal
import subprocess
import time
from pathlib import Path
from typing import Any, Callable


MAX_GIT_INVENTORY_BYTES = 4_194_304
MAX_GIT_STATUS_BYTES = 4_194_304
MAX_GIT_STDERR_BYTES = 4_194_304
GIT_TIMEOUT_SECONDS = 10.0
FAIL_OPEN_WARNING = "Sandbox could not be applied, continuing without sandbox"


class SandboxError(Exception):
    """Typed failure for root, SPI, and bounded Git operations."""

    _CODES = frozenset({"INVALID_ROOT", "INVALID_WORKTREE", "ACP_SANDBOX_ERROR", "OUTPUT_OVERFLOW"})

    def __init__(self, code: str, message: str = "") -> None:
        if code not in self._CODES:
            raise ValueError(f"unknown sandbox error code: {code}")
        self.code = code
        self.message = message or code
        super().__init__(self.message)


def _error(code: str, message: str) -> SandboxError:
    return SandboxError(code, message)


def _canonical_root(root: Any) -> Path:
    try:
        path = Path(root).expanduser().resolve(strict=True)
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        raise _error("INVALID_ROOT", "root is not an existing directory") from exc
    if not path.is_dir():
        raise _error("INVALID_ROOT", "root is not a directory")
    return path


def _run_bounded_git(
    root: Path | str,
    *args: str,
    max_bytes: int | None = None,
    timeout: float = GIT_TIMEOUT_SECONDS,
) -> bytes:
    """Run Git while incrementally draining both streams with cap+1 bounds."""

    root = _canonical_root(root)
    cap = MAX_GIT_STATUS_BYTES if max_bytes is None else int(max_bytes)
    process: subprocess.Popen[bytes] | None = None
    selector: selectors.BaseSelector | None = None
    stdout = bytearray()
    stderr = bytearray()
    deadline = time.monotonic() + max(0.01, float(timeout))
    try:
        process = subprocess.Popen(
            ["git", "-C", os.fspath(root), *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            start_new_session=True,
        )
        selector = selectors.DefaultSelector()
        for stream in (process.stdout, process.stderr):
            if stream is not None:
                selector.register(stream, selectors.EVENT_READ)
        while selector.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _error("ACP_SANDBOX_ERROR", "Git helper deadline expired")
            for key, _ in selector.select(timeout=min(remaining, 0.05)):
                stream = key.fileobj
                try:
                    chunk = os.read(stream.fileno(), 65_536)
                except (OSError, ValueError) as exc:
                    raise _error("ACP_SANDBOX_ERROR", "Git helper stream became unreadable") from exc
                if not chunk:
                    selector.unregister(stream)
                    continue
                target = stdout if stream is process.stdout else stderr
                if len(target) + len(chunk) > cap:
                    raise _error("OUTPUT_OVERFLOW", "Git output exceeds its byte bound")
                target.extend(chunk)
        if process.poll() is None:
            process.wait(timeout=max(0.0, deadline - time.monotonic()))
        if process.returncode != 0:
            raise _error("INVALID_ROOT", "Git helper failed")
        return bytes(stdout)
    except SandboxError:
        raise
    except subprocess.TimeoutExpired as exc:
        raise _error("ACP_SANDBOX_ERROR", "Git helper deadline expired") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise _error("INVALID_ROOT", "Git helper could not run") from exc
    finally:
        if selector is not None:
            try:
                selector.close()
            except Exception:
                pass
        if process is not None:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except OSError:
                    pass
                try:
                    process.wait(timeout=min(0.5, max(0.0, deadline - time.monotonic())))
                except (OSError, subprocess.TimeoutExpired):
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except OSError:
                        pass
                    try:
                        process.wait(timeout=min(0.5, max(0.0, deadline - time.monotonic())))
                    except (OSError, subprocess.TimeoutExpired):
                        pass
            for stream in (process.stdout, process.stderr):
                try:
                    if stream is not None:
                        stream.close()
                except (OSError, ValueError):
                    pass


def git_inventory(root: Path | str) -> bytes:
    return _run_bounded_git(root, "ls-files", "-z", "--cached", max_bytes=MAX_GIT_INVENTORY_BYTES)


def git_status(root: Path | str) -> bytes:
    return _run_bounded_git(
        root,
        "status",
        "--porcelain=v1",
        "-z",
        "--untracked-files=all",
        max_bytes=MAX_GIT_STATUS_BYTES,
    )


def run_bounded_git(
    root: Path | str,
    *args: str,
    max_bytes: int | None = None,
    timeout: float = GIT_TIMEOUT_SECONDS,
) -> bytes:
    """Public bounded Git helper for runner validation and status capture."""

    return _run_bounded_git(root, *args, max_bytes=max_bytes, timeout=timeout)


def status_bytes(root: Path | str) -> bytes:
    return git_status(root)


def reject_fail_open_warning(stderr: bytes | bytearray | str) -> None:
    if isinstance(stderr, str):
        text = stderr
    else:
        try:
            text = bytes(stderr).decode("utf-8", "replace")
        except (TypeError, ValueError) as exc:
            raise _error("ACP_SANDBOX_ERROR", "sandbox stderr is invalid") from exc
    if FAIL_OPEN_WARNING in text:
        raise _error("ACP_SANDBOX_ERROR", "sandbox fail-open warning observed")


check_fail_open_warning = reject_fail_open_warning


def validate_git_root(root: Path | str) -> Path:
    """Require the canonical top level of an existing Git worktree."""

    canonical = _canonical_root(root)
    try:
        raw_top = _run_bounded_git(
            canonical,
            "rev-parse",
            "--show-toplevel",
            max_bytes=MAX_GIT_STATUS_BYTES,
        )
    except SandboxError:
        raise
    except (OSError, subprocess.SubprocessError) as exc:
        raise _error("INVALID_ROOT", "root is not a Git worktree") from exc
    try:
        top = Path(raw_top.decode("utf-8").strip()).resolve(strict=True)
    except (OSError, RuntimeError, UnicodeError, ValueError) as exc:
        raise _error("INVALID_ROOT", "Git top level is invalid") from exc
    if top != canonical:
        raise _error("INVALID_ROOT", "root must be the Git worktree top level")
    return canonical


def select_probe_file(root: Path | str) -> Path:
    """Select the first existing regular tracked file by raw path bytes."""

    canonical = validate_git_root(root)
    raw_inventory = git_inventory(canonical)
    entries = sorted(part for part in raw_inventory.split(b"\x00") if part)
    for raw in entries:
        try:
            relative = os.fsdecode(raw)
            candidate = canonical / relative
            if candidate.is_symlink():
                continue
            resolved = candidate.resolve(strict=True)
            if not resolved.is_relative_to(canonical) or not resolved.is_file():
                continue
            return resolved
        except (OSError, RuntimeError, UnicodeError, ValueError):
            continue
    raise _error("INVALID_ROOT", "Git root has no existing regular tracked file")


def _default_identity(pid: int) -> tuple[int, int]:
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        raise _error("ACP_SANDBOX_ERROR", "sandbox PID is invalid")
    try:
        os.kill(pid, 0)
    except OSError as exc:
        raise _error("ACP_SANDBOX_ERROR", "sandbox child is not live") from exc
    try:
        return pid, os.getpgid(pid)
    except OSError as exc:
        raise _error("ACP_SANDBOX_ERROR", "sandbox child identity is unavailable") from exc


def _missing_spi(pid: int, operation: str, path: str) -> int:
    raise _error("ACP_SANDBOX_ERROR", "sandbox SPI is unavailable")


class SandboxProbe:
    """Run exactly four same-PID read/write checks at each checkpoint."""

    def __init__(
        self,
        *,
        sandbox_check: Callable[[int, str, str], Any] | None = None,
        identity: Callable[[int], Any] | None = None,
    ) -> None:
        self.sandbox_check = sandbox_check or _missing_spi
        self.identity = identity or _default_identity
        self._identity: Any = None
        self.checkpoints = 0

    def _live_identity(self, pid: int) -> Any:
        try:
            value = self.identity(pid)
        except SandboxError:
            raise
        except Exception as exc:
            raise _error("ACP_SANDBOX_ERROR", "sandbox child identity lookup failed") from exc
        if value is None or value is False:
            raise _error("ACP_SANDBOX_ERROR", "sandbox child identity is invalid")
        return value

    def _predicate(self, pid: int, operation: str, path: Path, *, allowed: bool) -> None:
        try:
            result = self.sandbox_check(pid, operation, os.fspath(path))
        except SandboxError:
            raise
        except Exception as exc:
            raise _error("ACP_SANDBOX_ERROR", "sandbox SPI call failed") from exc
        if isinstance(result, bool) or not isinstance(result, int):
            raise _error("ACP_SANDBOX_ERROR", "sandbox SPI result is invalid")
        if (allowed and result != 0) or (not allowed and result == 0):
            raise _error("ACP_SANDBOX_ERROR", "sandbox filesystem predicate failed")

    def check(self, pid: int, root: Path | str, existing_file: Path | str) -> None:
        canonical = _canonical_root(root)
        raw_probe = Path(existing_file).expanduser()
        if raw_probe.is_symlink():
            raise _error("ACP_SANDBOX_ERROR", "sandbox probe file is invalid")
        probe = raw_probe.resolve(strict=False)
        if not probe.is_relative_to(canonical) or not probe.is_file():
            raise _error("ACP_SANDBOX_ERROR", "sandbox probe file is invalid")
        current = self._live_identity(pid)
        if self._identity is None:
            self._identity = current
        elif current != self._identity:
            raise _error("ACP_SANDBOX_ERROR", "sandbox child identity changed")
        self._predicate(pid, "file-read*", canonical, allowed=True)
        self._predicate(pid, "file-read*", probe, allowed=True)
        self._predicate(pid, "file-write*", canonical, allowed=False)
        self._predicate(pid, "file-write*", probe, allowed=False)
        self.checkpoints += 1


class SandboxLifecycle:
    """Bind the three review checks to the ACP exchange lifecycle."""

    _STAGES = ("after_spawn", "after_session_new", "before_prompt")

    def __init__(
        self,
        probe: SandboxProbe,
        *,
        pid: int,
        root: Path | str,
        existing_file: Path | str,
    ) -> None:
        if not callable(getattr(probe, "check", None)):
            raise _error("ACP_SANDBOX_ERROR", "sandbox probe is invalid")
        self._probe = probe
        self._pid = pid
        self._root = root
        self._existing_file = existing_file
        self._next_stage = 0
        self.stage_history: list[str] = []

    @property
    def checkpoints(self) -> int:
        return len(self.stage_history)

    def _checkpoint(self, stage: str) -> None:
        if self._next_stage >= len(self._STAGES) or self._STAGES[self._next_stage] != stage:
            raise _error("ACP_SANDBOX_ERROR", "sandbox lifecycle checkpoint order is invalid")
        self._probe.check(self._pid, self._root, self._existing_file)
        self.stage_history.append(stage)
        self._next_stage += 1

    def after_spawn(self) -> None:
        self._checkpoint("after_spawn")

    def after_session_new(self) -> None:
        self._checkpoint("after_session_new")

    def before_prompt(self) -> None:
        self._checkpoint("before_prompt")


__all__ = [
    "FAIL_OPEN_WARNING",
    "GIT_TIMEOUT_SECONDS",
    "MAX_GIT_INVENTORY_BYTES",
    "MAX_GIT_STATUS_BYTES",
    "SandboxError",
    "SandboxLifecycle",
    "SandboxProbe",
    "check_fail_open_warning",
    "git_inventory",
    "git_status",
    "reject_fail_open_warning",
    "run_bounded_git",
    "select_probe_file",
    "status_bytes",
    "validate_git_root",
]
